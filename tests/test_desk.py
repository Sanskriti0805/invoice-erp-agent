"""The desk over HTTP, with the in-memory ERP: roles, and every way posting must be refused."""
import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.checks import Policy
from agent.run import process
from dataclasses import asdict
from service.desk import router
from service.store import Store

from .fakes import A_PERSON, ROOT, TRUTH, FakeDb, FakeOdoo, RecordedModel

PRACTICE = {r["id"]: r for r in json.loads((ROOT / "results" / "practice-1" / "results.json").read_text("utf-8"))}
FILES = {t["id"]: ROOT / t["file"] for t in TRUTH}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    for role in ("reader", "clerk", "poster"):
        monkeypatch.setenv(f"DESK_TOKEN_{role.upper()}", f"t-{role}")
    d = type("Desk", (), {})()
    d.db, d.store = FakeDb(), Store(tmp_path)
    app = FastAPI()
    app.include_router(router(d.store, erp_factory=lambda role: FakeOdoo(d.db, role)))
    d.http = TestClient(app)

    def call(role, method, path, **kw):
        return d.http.request(method, f"/desk{path}", headers={"authorization": f"Bearer t-{role}", "x-asked-by": "test"}, **kw)

    def arrive(pid, change=None):
        """A practice invoice comes in through the agent, exactly as the service's worker does it."""
        raw = json.loads(json.dumps(PRACTICE[pid]["raw"]))
        if change:
            change(raw)
        item = d.store.add(f"{pid}.pdf", FILES[pid].read_bytes(), "x")
        m = RecordedModel(raw)
        res = process(d.store.pdf_path(item["id"]), FakeOdoo(d.db), m, m, m, Policy(), 2, today=date(2026, 12, 25), marker=item["id"])
        d.store.finish(item["id"], "posted" if res.decision == "post" else "held", asdict(res))
        return item["id"]
    d.call, d.arrive = call, arrive
    return d


def codes(r): return {x["code"] for x in r.json()["detail"]["reasons"]}
def post(desk, ref): return desk.call("poster", "POST", "/post", json={"ref": ref})
def posted(desk): return [b for b in desk.db.bills.values() if b["state"] == "posted"]
def typed(pid="P02"): return json.loads(json.dumps(PRACTICE[pid]["raw"]))


ROUTES = [("GET", "/held", "reader"), ("GET", "/invoice?ref={id}", "reader"), ("GET", "/purchase-orders/P00017", "reader"),
          ("POST", "/drafts", "clerk"), ("POST", "/post", "poster")]


@pytest.mark.parametrize("role", ["reader", "clerk", "poster", "nobody"])
@pytest.mark.parametrize("method,path,needs", ROUTES)
def test_every_role_on_every_route(desk, role, method, path, needs):
    item = desk.arrive("P03")
    kw = {"/drafts": {"json": typed()}, "/post": {"json": {"ref": item}}}.get(path, {})
    before = json.dumps(desk.db.bills, default=str)
    code = desk.call(role, method, path.replace("{id}", item), **kw).status_code
    rank = ["reader", "clerk", "poster"]
    if role == "nobody":
        assert code == 401
    elif rank.index(role) < rank.index(needs):
        assert code == 403
    else:
        assert code in (200, 201, 409)          # 409: allowed to ask, refused by the checks
    if code in (401, 403, 409):
        assert json.dumps(desk.db.bills, default=str) == before, "a refusal must change nothing"


def test_no_tokens_configured_means_closed(desk, monkeypatch):
    for role in ("READER", "CLERK", "POSTER"):
        monkeypatch.delenv(f"DESK_TOKEN_{role}")
    assert desk.http.get("/desk/held", headers={"authorization": "Bearer "}).status_code == 401


@pytest.mark.parametrize("pid,code", [("P03", "quantity_over_po"), ("P05", "arithmetic_mismatch"), ("P08", "no_po_reference")])
def test_poster_cannot_post_a_broken_invoice(desk, pid, code):
    r = post(desk, desk.arrive(pid))
    assert r.status_code == 409 and code in codes(r) and not posted(desk)


def test_poster_cannot_post_a_duplicate(desk):
    desk.arrive("P07")
    second = desk.arrive("P09")                 # same supplier and number as P07
    r = post(desk, second)
    assert r.status_code == 409 and codes(r) == {"no_draft_of_its_own"} and len(posted(desk)) == 1


def test_a_hold_that_has_been_resolved_can_be_posted_once(desk):
    order = desk.db.orders.pop("P00016")        # the invoice arrives before its order is in the ERP
    item = desk.arrive("P02")
    assert "po_not_found" in codes(post(desk, item))
    desk.db.orders["P00016"] = order
    r = post(desk, item)
    assert r.status_code == 200 and r.json()["already_posted"] is False
    assert posted(desk)[0]["origin"] == "P00016", "the bill is now linked to the order"
    assert post(desk, item).json()["already_posted"] is True
    assert len(desk.db.bills) == 1 and desk.store.get(item)["status"] == "posted"


def test_a_doubtful_reading_stays_doubtful(desk):
    # the model returned a total that is not on the page; later the "order" is fine, the reading still is not
    item = desk.arrive("P02", lambda raw: raw.update(invoice_number="INV-2026-0425"))
    r = post(desk, item)
    assert r.status_code == 409 and "value_not_in_document" in codes(r)


def test_a_draft_a_person_has_edited_is_theirs(desk):
    order = desk.db.orders.pop("P00016")
    item = desk.arrive("P02")
    desk.db.orders["P00016"] = order
    desk.db.bills[1]["editor"] = A_PERSON
    r = post(desk, item)
    assert r.status_code == 409 and codes(r) == {"changed_by_a_person"}


def test_an_invented_invoice_cannot_be_posted(desk):
    """The attack this design has to survive: type in a perfect invoice for a real open order, then post it."""
    r = desk.call("poster", "POST", "/drafts", json=typed("P02"))
    assert r.status_code == 201 and [x["code"] for x in r.json()["reasons"]] == ["no_document"]
    p = post(desk, r.json()['id'])
    assert p.status_code == 409 and codes(p) == {"no_document"} and not posted(desk)


def test_typing_in_a_known_number_creates_nothing(desk):
    desk.arrive("P02")
    r = desk.call("clerk", "POST", "/drafts", json=typed("P02"))
    assert r.status_code == 409 and codes(r) == {"duplicate_invoice"} and len(desk.db.bills) == 1


def test_markup_in_typed_fields_is_escaped(desk):
    raw = typed(); raw["supplier_name"] = "<script>alert(1)</script>"
    desk.call("clerk", "POST", "/drafts", json=raw)
    assert "<script>" not in "".join(desk.db.bills[1]["notes"])


def test_people_may_use_the_invoice_number(desk):
    order = desk.db.orders.pop("P00016")
    desk.arrive("P02")
    desk.db.orders["P00016"] = order
    r = desk.call("reader", "GET", "/invoice", params={"ref": "inv-2026-0424"})
    assert [x["status"] for x in r.json()] == ["held"]
    assert post(desk, "INV-2026-0424").json()["posted"] is True


def test_a_number_that_fits_two_invoices_is_never_guessed(desk):
    desk.arrive("P07"); desk.arrive("P09")
    assert len(desk.call("reader", "GET", "/invoice", params={"ref": "RE-26-10348"}).json()) == 2
    r = post(desk, "RE-26-10348")
    assert r.status_code == 409 and codes(r) == {"more_than_one_match"} and len(posted(desk)) == 1


def test_unknown_references_are_not_found(desk):
    assert post(desk, "NOPE").status_code == 404
    assert desk.call("reader", "GET", "/invoice", params={"ref": "%"}).status_code == 404
