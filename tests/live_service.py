"""The real desk on a real Odoo, for end-to-end tests: only the model is replaced, by its own earlier
readings. Run after `python -m erp.reset`:

    python -m tests.live_service        serves on 127.0.0.1:8080 until stopped

Six practice invoices are taken in at start-up. One of them (P02) arrives while its purchase order
is missing, so that a test can restore the order and watch the hold clear.
"""
import json
import tempfile
from dataclasses import asdict
from datetime import date

import uvicorn
from fastapi import FastAPI

from agent.checks import Policy
from agent.erp import Odoo
from agent.run import load_env, process
from service.desk import router
from service.store import Store

from .fakes import ROOT, TRUTH, RecordedModel

ORDER = "P00016"                                        # the order practice invoice P02 refers to


def build_app() -> FastAPI:
    load_env()
    erp, store = Odoo(), Store(tempfile.mkdtemp())
    readings = {r["id"]: r["raw"] for r in json.loads((ROOT / "results/practice-1/results.json").read_text("utf-8"))}
    order_id = erp.purchase_order(ORDER).id
    erp.call("purchase.order", "write", ids=[order_id], vals={"name": f"{ORDER}-not-yet"})
    reviewer, ids = erp.reviewer_id("admin"), {}
    for pid in ("P02", "P03", "P05", "P07", "P08", "P09"):
        file = ROOT / next(t["file"] for t in TRUTH if t["id"] == pid)
        item, m = store.add(f"{pid}.pdf", file.read_bytes(), "x"), RecordedModel(readings[pid])
        res = process(store.pdf_path(item["id"]), erp, m, m, m, Policy(), reviewer, today=date(2026, 12, 25), marker=item["id"])
        store.finish(item["id"], "posted" if res.decision == "post" else "held", asdict(res))
        ids[pid] = item["id"]

    app = FastAPI()
    app.include_router(router(store))

    @app.get("/test/ids")
    def test_ids(): return ids

    @app.post("/test/restore-order")
    def restore(): return erp.call("purchase.order", "write", ids=[order_id], vals={"name": ORDER})

    @app.get("/test/bills")
    def bills(): return erp.call("account.move", "search_read", domain=[["move_type", "=", "in_invoice"]],
                                 fields=["name", "state", "ref", "amount_total", "invoice_origin", "write_uid", "activity_ids"])
    return app


if __name__ == "__main__":
    uvicorn.run(build_app(), host="127.0.0.1", port=8080, log_level="warning")
