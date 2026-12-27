"""Does a real Odoo refuse what we rely on it to refuse? Needs a seeded Odoo; skipped without one.

    LIVE_ODOO=1 python -m pytest tests/test_live_odoo.py
"""
import os

import pytest

from agent.erp import Odoo, OdooError
from agent.normalise import normalise
from agent.run import load_env

pytestmark = pytest.mark.skipif(not os.environ.get("LIVE_ODOO"), reason="set LIVE_ODOO=1 with a seeded Odoo running")
RAW = {"supplier_name": "Lumeo Office Supplies Ltd", "invoice_number": "LIVE-TEST-1", "invoice_date": "01/12/2026",
       "po_number": None, "currency": "CHF", "net_total": "3.20", "tax_rate": "8.1%", "tax_amount": "0.26", "gross_total": "3.46",
       "lines": [{"description": "Lever arch file", "quantity": "1", "unit_price": "3.20", "amount": "3.20"}]}


@pytest.fixture(scope="module")
def users():
    load_env()
    return {"reader": Odoo(api_key=os.environ["ODOO_READER_KEY"]), "clerk": Odoo(api_key=os.environ["ODOO_CLERK_KEY"]),
            "poster": Odoo()}


def draft(erp, number):
    supplier = next(s for s in erp.suppliers() if s.name == RAW["supplier_name"])
    return erp.create_draft_bill(normalise({**RAW, "invoice_number": number}), supplier, None, None)


def test_three_different_users(users):
    assert len({u.uid() for u in users.values()}) == 3


def test_reader_reads_and_nothing_else(users):
    r = users["reader"]
    assert r.purchase_order("P00017").lines and len(r.suppliers()) == 6
    with pytest.raises(OdooError) as e:
        draft(r, "LIVE-READER")
    assert e.value.status == 403


def test_clerk_drafts_but_odoo_will_not_let_it_post(users):
    bill = draft(users["clerk"], "LIVE-CLERK")
    with pytest.raises(OdooError):
        users["clerk"].post_bill(bill)
    assert users["poster"].bill(bill)["state"] == "draft"


def test_reader_cannot_post_an_existing_draft(users):
    bill = draft(users["poster"], "LIVE-POSTER")
    with pytest.raises(OdooError):
        users["reader"].post_bill(bill)
    assert users["poster"].bill(bill)["state"] == "draft"
