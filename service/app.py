"""The always-on invoice service.

    PUT  /invoices/{filename}   hand in a PDF (the body is the file). Returns its queue id at once.
    GET  /invoices/{id}         what became of it
    GET  /invoices?status=...   list
    GET  /health                200 only if the ERP, the model and the queue are all fine
    GET  /live                  the process is up (used by Kubernetes to restart a hung process)
    GET  /metrics               counters in Prometheus text format

Start it with:  uvicorn service.app:app --host 0.0.0.0 --port 8080
"""
import hashlib
import json
import logging
import os
import sys
import threading
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from agent.run import build, load_env

from .desk import router as desk_router
from .health import check_erp, check_model, health
from .store import Store
from .worker import Worker


class JsonLogs(logging.Formatter):
    """One JSON object per line, so a log collector can filter on fields."""
    KEEP = ("item", "file", "status", "attempts", "resumed", "seconds", "reasons", "what", "attempt", "in_seconds")

    def format(self, record: logging.LogRecord) -> str:
        out = {"time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
               "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        out.update({k: getattr(record, k) for k in self.KEEP if hasattr(record, k)})
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info)[-800:]
        return json.dumps(out, ensure_ascii=False)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonLogs())
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
log = logging.getLogger("service")


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.finished = {"posted": 0, "held": 0, "failed": 0}
        self.retries = {"erp": 0, "model": 0}
        self.seconds_sum = 0.0
        self.received = 0

    def done(self, status: str, seconds: float):
        with self.lock:
            self.finished[status] += 1
            self.seconds_sum += seconds

    def retry(self, what: str):
        with self.lock:
            self.retries[what] += 1

    def text(self, store: Store, healthy: bool) -> str:
        counts = store.counts()
        lines = ["# TYPE invoice_agent_healthy gauge", f"invoice_agent_healthy {int(healthy)}",
                 "# TYPE invoice_agent_received_total counter", f"invoice_agent_received_total {self.received}",
                 "# TYPE invoice_agent_finished_total counter"]
        lines += [f'invoice_agent_finished_total{{status="{k}"}} {v}' for k, v in self.finished.items()]
        lines += ["# TYPE invoice_agent_retries_total counter"]
        lines += [f'invoice_agent_retries_total{{dependency="{k}"}} {v}' for k, v in self.retries.items()]
        lines += ["# TYPE invoice_agent_processing_seconds_sum counter",
                  f"invoice_agent_processing_seconds_sum {self.seconds_sum:.3f}",
                  "# TYPE invoice_agent_queue gauge"]
        lines += [f'invoice_agent_queue{{status="{k}"}} {v}' for k, v in counts.items()]
        lines += ["# TYPE invoice_agent_oldest_unfinished_seconds gauge",
                  f"invoice_agent_oldest_unfinished_seconds {store.oldest_unfinished_age():.0f}"]
        return "\n".join(lines) + "\n"


load_env()                                              # a local .env, if there is one
store = Store(os.environ.get("DATA_DIR", "./service-data"))
metrics = Metrics()

_ocr = os.environ.get("OCR_MODEL", "glm-ocr")
NEEDED_MODELS = sorted({os.environ.get("TEXT_MODEL", "bonsai-2:9b"), os.environ.get("VISION_MODEL", "bonsai-2:9b")}
                       | ({_ocr} if _ocr else set()))


def dependency_ok(what: str) -> bool:
    """Used by the worker to tell an outage (wait) from a problem with one invoice (strike)."""
    try:
        parts = worker._parts()
    except Exception:
        return False                                    # the ERP client cannot even be built
    if what == "model":
        return check_model(NEEDED_MODELS, parts[1])["ok"]
    return check_erp(parts[0])["ok"]


worker = Worker(store, build, metrics, dependency_ok)

app = FastAPI(title="invoice-erp-agent", docs_url=None, redoc_url=None)
app.include_router(desk_router(store))


@app.on_event("startup")
def start_worker():
    worker.start()
    log.info("service started")


def _health() -> tuple[bool, dict]:
    try:
        parts = worker._parts()
    except Exception as e:                              # the ERP was never reachable since start-up
        return False, {"ok": False, "checks": {"erp": {"ok": False, "error": str(e)[:300]}}}
    return health(parts[0], store, NEEDED_MODELS, parts[1])


@app.put("/invoices/{filename}", status_code=202)
async def receive(filename: str, request: Request):
    body = await request.body()
    if not body.startswith(b"%PDF"):
        raise HTTPException(400, "the body must be a PDF file")
    item = store.add(filename, body, hashlib.sha256(body).hexdigest())
    metrics.received += 1
    log.info("invoice received", extra={"item": item["id"], "file": filename})
    return {"id": item["id"], "status": item["status"]}


@app.get("/invoices/{item_id}")
def one(item_id: str, full: bool = False):
    item = store.get(item_id)
    if item is None:
        raise HTTPException(404, "no such invoice")
    if full:
        item["result"] = store.result(item_id)
    return item


@app.get("/invoices")
def many(status: str | None = None):
    return store.list(status)


@app.post("/invoices/{item_id}/retry")
def retry(item_id: str):
    """Put a failed invoice back in the queue, once a person has dealt with whatever blocked it."""
    if not store.requeue(item_id):
        raise HTTPException(409, "only an invoice with status 'failed' can be retried")
    log.info("failed invoice requeued by hand", extra={"item": item_id})
    return store.get(item_id)


@app.get("/health")
def get_health():
    ok, body = _health()
    return JSONResponse(body, status_code=200 if ok else 503)


@app.get("/live")
def live():
    return {"ok": True, "worker_alive": worker.is_alive()} if worker.is_alive() else Response(status_code=500)


@app.get("/metrics")
def get_metrics():
    ok, _ = _health()
    return PlainTextResponse(metrics.text(store, ok))
