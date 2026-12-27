"""Takes invoices off the queue and runs the agent on them, one at a time, in arrival order.

What happens to an invoice after the agent has looked at it:

    posted / held     final. It is in the ERP, as a posted bill or as a draft for a person.

    something failed  the worker first asks: is the thing it depends on (ERP, model) healthy?

      not healthy     an outage. The invoice waits and is tried again, for as long as it takes.
                      While it waits the worker checks every few seconds, and carries on the
                      moment the dependency is back. An outage never costs an invoice.

      healthy         then the problem is this invoice, not the world. That is a "strike".
                      After STRIKES strikes it is set aside so it cannot block the queue:
                        model could not read it  ->  a draft bill "could not be read"
                        ERP keeps refusing it    ->  status "failed"; /health goes red until a
                                                     person looks (POST /invoices/{id}/retry)

Every item carries a marker that is written onto the bill the moment it is created. If the
service dies between "create the draft" and "post it", the next attempt finds that bill by its
marker and finishes it, instead of creating a second one.
"""
import logging
import os
import threading
import time
from dataclasses import asdict
from datetime import date

from agent.erp import OdooError
from agent.run import process

from .store import Store

log = logging.getLogger("worker")
BACKOFF = [5, 15, 45, 120, 300]
# The worker and the desk both write to the ERP. "Is it a duplicate?" and "create it" are separate
# calls, so only one of them may be inside that sequence at a time.
ERP_WRITES = threading.Lock()
STRIKES = int(os.environ.get("STRIKES_BEFORE_SETTING_ASIDE", "3"))
PROBE_EVERY = float(os.environ.get("OUTAGE_PROBE_SECONDS", "5"))


class Worker(threading.Thread):
    def __init__(self, store: Store, parts_factory, metrics, dependency_ok):
        """`dependency_ok(what)` answers "is the ERP / the model healthy right now?" (what: "erp" or "model")."""
        super().__init__(daemon=True, name="worker")
        self.store, self.parts_factory, self.metrics, self.dependency_ok = store, parts_factory, metrics, dependency_ok
        self.parts = None
        self.stop_flag = threading.Event()
        self._last_probe = 0.0

    def _parts(self):
        """ERP client, models and reviewer. Built lazily, because at start-up the ERP may be down."""
        if self.parts is None:
            self.parts = self.parts_factory()
        return self.parts

    def run(self):
        taken_back = self.store.release_interrupted()
        log.info("worker started")
        if taken_back:
            log.warning(f"{taken_back} invoice(s) were interrupted by the last shutdown and are queued again")
        while not self.stop_flag.is_set():
            item = self.store.claim()
            if item is None:
                self._wake_if_dependency_is_back()
                time.sleep(1)
                continue
            try:
                self.handle(item)
            except Exception as e:                     # never let one invoice stop the worker
                log.exception("unexpected error", extra={"item": item["id"]})
                if self._failed(item, "erp", repr(e), None):
                    self._finish(item, "failed", {"decision": "hold", "reasons": [f"internal_error: {e!r}"],
                                                  "errors": [repr(e)]}, 0)

    def _wake_if_dependency_is_back(self) -> None:
        """The head of the queue is waiting out an outage: look every few seconds whether it is over."""
        if time.time() - self._last_probe < PROBE_EVERY:
            return
        self._last_probe = time.time()
        head = self.store.head()
        if head and head["status"] == "waiting" and head["next_attempt_at"] > time.time():
            what = "model" if (head["last_error"] or "").startswith("model") else "erp"
            if self.dependency_ok(what):
                self.store.make_due(head["id"])
                log.info("dependency is back, resuming", extra={"item": head["id"], "what": what})

    def _delay(self, item: dict) -> int:
        return BACKOFF[min(item["attempts"], len(BACKOFF)) - 1]

    def _failed(self, item: dict, what: str, error: str, result: dict | None) -> bool:
        """Decide between "outage: wait" and "strike". Returns True if the caller should set it aside."""
        if what == "erp":
            self.parts = None                           # rebuild the ERP client next time: the key may have changed
        if not self.dependency_ok(what):
            self.metrics.retry(what)
            self.store.retry_later(item["id"], self._delay(item), f"{what} unavailable: {error}")
            log.warning("dependency unavailable, will retry",
                        extra={"item": item["id"], "what": what, "attempt": item["attempts"], "in_seconds": self._delay(item)})
            return False
        strikes = self.store.strike(item["id"])
        if strikes < STRIKES:
            self.metrics.retry(what)
            self.store.retry_later(item["id"], BACKOFF[0], f"{what} error while healthy (strike {strikes}): {error}")
            log.warning(f"{what} is healthy but this invoice failed (strike {strikes} of {STRIKES})",
                        extra={"item": item["id"], "what": what, "attempt": item["attempts"]})
            return False
        return True

    def handle(self, item: dict) -> None:
        try:
            erp, text_model, vision_model, ocr_model, policy, reviewer = self._parts()
        except (OdooError, KeyError, OSError) as e:     # cannot even reach the ERP to start
            if self._failed(item, "erp", str(e), None):
                self._finish(item, "failed", {"decision": "hold", "reasons": [f"erp_error: {e}"], "errors": [str(e)]}, 0)
            return

        t0 = time.perf_counter()
        with ERP_WRITES:
            res = process(self.store.pdf_path(item["id"]), erp, text_model, vision_model, ocr_model, policy,
                          reviewer, today=date.today(), marker=item["id"], service_mode=True)
        result = asdict(res)
        result["file"] = item["filename"]
        seconds = time.perf_counter() - t0

        model_failed = res.retryable and any(r.startswith("model_error") for r in res.reasons)
        erp_failed = bool(res.errors) and not model_failed and (res.retryable or res.bill_id is None)
        if model_failed:
            if self._failed(item, "model", "; ".join(res.errors), result):
                # The model is up and still cannot read this file: hand it to a person as a draft.
                res = process(self.store.pdf_path(item["id"]), erp, text_model, vision_model, ocr_model, policy,
                              reviewer, today=date.today(), marker=item["id"], service_mode=False)
                result = {**asdict(res), "file": item["filename"]}
                self._finish(item, "held" if res.bill_id else "failed", result, seconds)
            return
        if erp_failed:
            if self._failed(item, "erp", "; ".join(res.errors), result):
                self._finish(item, "failed", result, seconds)
            return
        self._finish(item, "posted" if res.decision == "post" else "held", result, seconds, res.resumed)

    def _finish(self, item: dict, status: str, result: dict, seconds: float, resumed: bool = False) -> None:
        self.store.finish(item["id"], status, result)
        self.metrics.done(status, seconds)
        level = logging.ERROR if status == "failed" else logging.INFO
        log.log(level, "invoice finished", extra={"item": item["id"], "file": item["filename"], "status": status,
                                                  "attempts": item["attempts"], "resumed": resumed,
                                                  "seconds": round(seconds, 2),
                                                  "reasons": [r.split(":")[0] for r in result.get("reasons", [])]})
