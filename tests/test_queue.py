"""The queue's promises: arrival order, nothing lost at a crash, outages told apart from bad invoices."""
import time

from service.health import check_queue
from service.store import Store
from service.worker import Worker


class NoMetrics:
    def retry(self, what): pass
    def done(self, status, seconds): pass


def test_strict_arrival_order_and_crash_recovery(tmp_path):
    s = Store(tmp_path)
    a, b = s.add("a.pdf", b"%PDF a", "x"), s.add("b.pdf", b"%PDF b", "y")
    assert s.claim()["id"] == a["id"] and s.claim() is None
    s.retry_later(a["id"], 0.2, "down")
    assert s.claim() is None, "a waiting invoice holds back the ones behind it"
    time.sleep(0.25)
    assert s.claim()["attempts"] == 2
    assert s.release_interrupted() == 1 and s.claim()["id"] == a["id"]
    s.finish(a["id"], "posted", {"decision": "post", "reasons": []})
    assert s.claim()["id"] == b["id"]


def test_outage_waits_but_a_bad_invoice_is_set_aside(tmp_path):
    s = Store(tmp_path)
    item, erp_ok = s.add("a.pdf", b"%PDF", "x"), {"v": False}
    def no_erp(): raise KeyError("no erp")
    w = Worker(s, no_erp, NoMetrics(), lambda what: erp_ok["v"])
    for _ in range(5):
        s.make_due(item["id"]); w.handle(s.claim())
    assert s.get(item["id"])["status"] == "waiting", "an outage never gives up on an invoice"
    erp_ok["v"] = True
    for _ in range(3):
        s.make_due(item["id"]); w.handle(s.claim())
    assert s.get(item["id"])["status"] == "failed" and not check_queue(s)["ok"]
    assert s.requeue(item["id"]) and s.get(item["id"])["status"] == "queued"
