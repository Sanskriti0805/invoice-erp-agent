"""Takes invoices off the queue and runs the agent on them, one at a time.

What happens to an invoice after the agent has looked at it:

    posted / held          final. It is in the ERP, as a posted bill or as a draft for a person.
    model or ERP was down  not final. It goes back to the queue and is retried with a growing
                           pause (5 s, 15 s, 45 s, ... up to 5 minutes), for as long as it takes.
                           An outage must never turn into lost or half-done invoices.
    model keeps failing    after MODEL_GIVE_UP_AFTER attempts on a model that is reachable but
                           cannot read this file, it becomes a draft bill "could not be read".
    ERP said no (4xx)      final, status "failed". Retrying will not help; a person must look.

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
MODEL_GIVE_UP_AFTER = int(os.environ.get("MODEL_GIVE_UP_AFTER", "8"))


class Worker(threading.Thread):
    def __init__(self, store: Store, parts_factory, metrics):
        super().__init__(daemon=True, name="worker")
        self.store, self.parts_factory, self.metrics = store, parts_factory, metrics
        self.parts = None
        self.stop_flag = threading.Event()

    def _parts(self):
        """ERP client, models and reviewer. Built lazily, because at start-up the ERP may be down."""
        if self.parts is None:
            self.parts = self.parts_factory()
        return self.parts

    def run(self):
        taken_back = self.store.release_interrupted()
        log.info("worker started", extra={"attempts": taken_back} if taken_back else {})
        if taken_back:
            log.warning(f"{taken_back} invoice(s) were interrupted by the last shutdown and are queued again")
        while not self.stop_flag.is_set():
            item = self.store.claim()
            if item is None:
                time.sleep(1)
                continue
            try:
                self.handle(item)
            except Exception as e:                     # never let one invoice stop the worker
                log.exception("unexpected error", extra={"item": item["id"]})
                self.store.retry_later(item["id"], BACKOFF[min(item["attempts"], len(BACKOFF)) - 1], repr(e))

    def handle(self, item: dict) -> None:
        delay = BACKOFF[min(item["attempts"], len(BACKOFF)) - 1]
        try:
            erp, text_model, vision_model, ocr_model, policy, reviewer = self._parts()
        except (OdooError, KeyError) as e:             # cannot even reach the ERP to start
            self.metrics.retry("erp")
            self.store.retry_later(item["id"], delay, f"erp unavailable: {e}")
            log.warning("erp unavailable, will retry", extra={"item": item["id"], "in_seconds": delay})
            return

        last_model_try = item["attempts"] >= MODEL_GIVE_UP_AFTER
        t0 = time.perf_counter()
        res = process(self.store.pdf_path(item["id"]), erp, text_model, vision_model, ocr_model, policy,
                      reviewer, today=date.today(), marker=item["id"], service_mode=not last_model_try)
        result = asdict(res)
        result["file"] = item["filename"]
        seconds = time.perf_counter() - t0

        if res.retryable:
            what = "model" if any(r.startswith("model_error") for r in res.reasons) else "erp"
            if what == "erp":
                self.parts = None       # rebuild the ERP client next time: the key may have changed
            self.metrics.retry(what)
            self.store.retry_later(item["id"], delay, "; ".join(res.errors) or what)
            log.warning("dependency unavailable, will retry",
                        extra={"item": item["id"], "what": what, "attempt": item["attempts"], "in_seconds": delay})
            return
        if res.errors and res.decision == "hold" and res.bill_id is None:
            status = "failed"                          # the ERP refused and nothing was written
        else:
            status = "posted" if res.decision == "post" else "held"
        self.store.finish(item["id"], status, result)
        self.metrics.done(status, seconds)
        log.info("invoice finished", extra={"item": item["id"], "file": item["filename"], "status": status,
                                            "attempts": item["attempts"], "resumed": res.resumed,
                                            "seconds": round(seconds, 2),
                                            "reasons": [r.split(":")[0] for r in res.reasons]})
