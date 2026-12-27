"""The desk: what an AI assistant may ask of this system, on behalf of a person.

The MCP server (mcp-server/, TypeScript) is the only client. It holds no rules and no ERP
credentials; everything that matters is decided here, by the same checks the agent itself uses.

Three roles. Each has its own token here AND its own user in Odoo, so a mistake in one layer
does not open the next:

    reader   list, read, look up orders           Odoo refuses it any write
    clerk    reader + create a draft bill         Odoo refuses to let it post
    poster   clerk + post a bill                  only if every check passes at that moment

Two rules hold for every role, the poster included:
  1. Posting re-runs all checks. While any reason to hold remains, the answer is no. Overriding
     a hold is a person's job, done in Odoo.
  2. An invoice typed in without a PDF can never be posted from here. Otherwise an assistant could
     make up an invoice that matches an open order, and post its own invention.
"""
import hmac
import logging
import os
import re
import uuid
from dataclasses import asdict
from datetime import date
from decimal import Decimal as D

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from agent.checks import ErpFacts, Policy, Reason, match_lines, match_supplier, run_checks
from agent.erp import Odoo, OdooError
from agent.normalise import normalise
from agent.run import Result, reasons_html

from .worker import ERP_WRITES

log = logging.getLogger("desk")
RANK = {"reader": 0, "clerk": 1, "poster": 2}
KEY_ENV = {"reader": "ODOO_READER_KEY", "clerk": "ODOO_CLERK_KEY", "poster": "ODOO_API_KEY"}
NO_DOCUMENT = "no_document:typed in without a PDF, so a person must compare it with the original"


class Refused(Exception):
    """The request is understood and the answer is no. Carries the reasons."""

    def __init__(self, reasons: list[Reason]):
        self.reasons = reasons


# -- the logic, free of HTTP so it can be tested directly ------------------------------------
def facts_for(inv, erp, policy: Policy, own_bill_id: int | None = None):
    supplier = match_supplier(inv.supplier_name, erp.suppliers(), policy.supplier_match_threshold)
    po = erp.purchase_order(inv.po_number) if inv.po_number else None
    same = erp.bills_with_number(supplier.id, inv.invoice_number) if supplier and inv.invoice_number else []
    if own_bill_id is not None:                      # our own draft is not a duplicate of itself
        same = [b for b in same if b["id"] != own_bill_id]
        if po:
            po.bill_ids = [i for i in po.bill_ids if i != own_bill_id]
    matched = match_lines(inv, po, policy.line_match_threshold) if po else None
    return supplier, po, same, matched


def post_if_clean(item_id: str, result: dict, erp, bot_uids: set[int], policy: Policy, today: date,
                  asked_by: str) -> dict:
    """Post this invoice's own draft if, right now, there is no reason to hold it. Else raise Refused."""
    own = erp.bill_by_marker(item_id)
    if own is None:
        raise Refused([Reason("no_draft_of_its_own", "there is no draft bill for this invoice; a repeated invoice "
                                                     "number is only noted on the bill that already exists")])
    if own["state"] == "posted":
        return {"posted": True, "already_posted": True, "bill_id": own["id"], "bill": own["name"]}
    if own["state"] != "draft":
        raise Refused([Reason("not_a_draft", f"the bill is in state '{own['state']}'")])
    if erp.last_editor(own["id"]) not in bot_uids:
        raise Refused([Reason("changed_by_a_person", "someone has edited this draft in Odoo, so it no longer is what "
                                                     "was checked; they should finish it there")])
    if not result.get("raw"):
        raise Refused([Reason("unreadable", "the invoice could not be read")])
    inv = normalise(result["raw"])
    supplier, po, same, matched = facts_for(inv, erp, policy, own["id"])
    reasons = run_checks(inv, result.get("reading_problems") or [], ErpFacts(supplier, po, same), policy, today, matched)
    if reasons:
        raise Refused(reasons)
    erp.rewrite_draft(own["id"], inv, supplier, po, matched)
    bill = erp.bill(own["id"])
    if abs(D(str(bill["amount_total"])) - inv.gross_total) > policy.amount_tolerance:
        raise Refused([Reason("erp_total_mismatch", f"Odoo computes {bill['amount_total']}, invoice says {inv.gross_total}")])
    erp.post_bill(own["id"])
    bill = erp.bill(own["id"])
    erp.close_todos(own["id"], f"Posted from the assistant desk for {asked_by}. All checks passed at that moment.")
    return {"posted": True, "already_posted": False, "bill_id": own["id"], "bill": bill["name"]}


def draft_from_fields(raw: dict, erp, policy: Policy, reviewer_login: str, today: date, asked_by: str) -> tuple[str, dict]:
    """Create a draft bill from typed fields. Always held for a person. Returns (item id, stored result)."""
    inv = normalise(raw)
    supplier, po, same, matched = facts_for(inv, erp, policy)
    if same:
        raise Refused([Reason("duplicate_invoice", f"invoice number {inv.invoice_number} already exists as "
                                                   f"{same[0].get('name') or 'a draft'} (id {same[0]['id']}, {same[0]['state']})")])
    reasons = run_checks(inv, [NO_DOCUMENT], ErpFacts(supplier, po, same), policy, today, matched)
    item_id = uuid.uuid4().hex[:20]
    bill_id = erp.create_draft_bill(inv, supplier, po, matched, item_id)
    erp.note(bill_id, f"<p>Entered from the assistant desk by {re.sub(r'[^A-Za-z0-9 ._-]', '', asked_by)}.</p>"
                      + reasons_html(reasons, inv, "typed"))
    erp.todo(bill_id, "Review an invoice entered without its PDF", erp.reviewer_id(reviewer_login))
    res = Result(file="(typed in)", decision="hold", reasons=[str(r) for r in reasons], bill_id=bill_id,
                 bill_state="draft", mode="typed", raw=raw, reading_problems=[NO_DOCUMENT])
    return item_id, asdict(res)


def split_reasons(reasons: list[str]) -> list[dict]:
    return [{"code": c, "detail": d.strip()} for c, _, d in (r.partition(":") for r in reasons)]


# -- HTTP --------------------------------------------------------------------------------------
class TypedLine(BaseModel):
    description: str = Field(max_length=300)
    quantity: str = Field(max_length=30)
    unit_price: str = Field(max_length=30)
    amount: str = Field(max_length=30)


class PostRequest(BaseModel):
    ref: str = Field(min_length=1, max_length=80)


class TypedInvoice(BaseModel):
    supplier_name: str = Field(max_length=200)
    invoice_number: str = Field(max_length=80)
    invoice_date: str = Field(max_length=40)
    po_number: str | None = Field(default=None, max_length=40)
    currency: str = Field(max_length=10)
    lines: list[TypedLine] = Field(min_length=1, max_length=100)
    net_total: str = Field(max_length=30)
    tax_rate: str = Field(max_length=20)
    tax_amount: str = Field(max_length=30)
    gross_total: str = Field(max_length=30)


def role_of(authorization: str = Header(default="")) -> str:
    """Which role this token belongs to. No tokens configured means the desk is closed."""
    given = authorization.removeprefix("Bearer ").strip()
    for role in RANK:
        expected = os.environ.get(f"DESK_TOKEN_{role.upper()}", "")
        if expected and given and hmac.compare_digest(given.encode(), expected.encode()):
            return role
    raise HTTPException(401, "unknown desk token")


def at_least(needed: str):
    def check(role: str = Depends(role_of)) -> str:
        if RANK[role] < RANK[needed]:
            log.warning("desk refused", extra={"what": f"{role} asked for a {needed} action"})
            raise HTTPException(403, f"the {role} role may not do this; it needs {needed}")
        return role
    return check


def router(store, policy: Policy | None = None, erp_factory=None) -> APIRouter:
    policy = policy or Policy()
    clients: dict[str, Odoo] = {}

    def erp(role: str):
        """Every call is made as the caller's own Odoo user, never as a stronger one."""
        if role not in clients:
            if erp_factory:
                clients[role] = erp_factory(role)
            else:
                key = os.environ.get(KEY_ENV[role])
                if not key:
                    raise HTTPException(503, f"no Odoo key configured for the {role} role")
                clients[role] = Odoo(api_key=key)
        return clients[role]

    def guarded(fn):
        try:
            return fn()
        except Refused as r:
            raise HTTPException(409, {"refused": True, "reasons": [{"code": x.code, "detail": x.detail} for x in r.reasons]})
        except OdooError as e:
            raise HTTPException(403 if e.status in (401, 403) else 502, f"Odoo: {e.message or e.name}"[:300])

    api = APIRouter(prefix="/desk")

    @api.get("/held")
    def held(role: str = Depends(at_least("reader"))):
        out = []
        for it in store.list("held"):
            raw = (store.result(it["id"]) or {}).get("raw") or {}
            out.append({"id": it["id"], "file": it["filename"], "supplier": raw.get("supplier_name"),
                        "invoice_number": raw.get("invoice_number"), "total": raw.get("gross_total"),
                        "currency": raw.get("currency"), "reasons": [r["code"] for r in split_reasons(it["reasons"])]})
        return out

    def find(ref: str) -> list[dict]:
        """People say "KIC/88221", not our internal id, so both work. A number can match several items:
        a repeated invoice keeps its own entry."""
        if re.fullmatch(r"[0-9a-f]{20}", ref) and (it := store.get(ref)):
            return [it]
        wanted = ref.strip().casefold()
        return [it for it in store.list() if wanted and
                str(((store.result(it["id"]) or {}).get("raw") or {}).get("invoice_number") or "").strip().casefold() == wanted]

    @api.get("/invoice")
    def invoice(ref: str = Query(max_length=80), role: str = Depends(at_least("reader"))):
        items = find(ref)
        if not items:
            raise HTTPException(404, f"no invoice with the number or id '{ref}'")
        out = []
        for it in items:
            res = store.result(it["id"]) or {}
            bill = guarded(lambda: erp(role).bill(it["bill_id"])) if it["bill_id"] else None
            out.append({"id": it["id"], "file": it["filename"], "status": it["status"], "source": res.get("mode"),
                        "invoice": res.get("raw"), "reasons": split_reasons(it["reasons"]), "bill": bill})
        return out

    @api.get("/purchase-orders/{number}")
    def order(number: str, role: str = Depends(at_least("reader"))):
        if not re.fullmatch(r"[A-Za-z0-9/_-]{1,40}", number):
            raise HTTPException(400, "not a purchase order number")
        po = guarded(lambda: erp(role).purchase_order(number))
        if po is None:
            raise HTTPException(404, f"purchase order {number} is not in the ERP")
        return {"number": po.number, "supplier": po.supplier_name, "date": po.order_date.isoformat(), "currency": po.currency,
                "state": po.state, "bill_ids": po.bill_ids,
                "lines": [{"description": ln.description, "quantity": str(ln.quantity), "unit_price": str(ln.unit_price),
                           "already_invoiced": str(ln.qty_invoiced)} for ln in po.lines]}

    @api.post("/drafts", status_code=201)
    def draft(body: TypedInvoice, role: str = Depends(at_least("clerk")), x_asked_by: str = Header(default="unknown")):
        with ERP_WRITES:
            item_id, result = guarded(lambda: draft_from_fields(
                body.model_dump(), erp(role), policy, os.environ.get("REVIEWER_LOGIN", "admin"), date.today(), x_asked_by))
            store.add_typed(item_id, f"(typed in) {body.invoice_number}", result)
        return {"id": item_id, "bill_id": result["bill_id"], "state": "draft", "reasons": split_reasons(result["reasons"])}

    @api.post("/post")
    def post(body: PostRequest, role: str = Depends(at_least("poster")), x_asked_by: str = Header(default="unknown")):
        items = find(body.ref)
        if not items:
            raise HTTPException(404, f"no invoice with the number or id '{body.ref}'")
        if len(items) > 1:                              # never guess which one was meant
            raise HTTPException(409, {"refused": True, "reasons": [{
                "code": "more_than_one_match", "detail": f"{len(items)} invoices carry the number {body.ref} "
                f"({', '.join(i['id'] + ' ' + i['status'] for i in items)}); a repeated number needs a person"}]})
        it, item_id = items[0], items[0]["id"]
        res = store.result(item_id)
        if it["status"] not in ("held", "posted"):
            raise HTTPException(409, {"refused": True, "reasons": [{"code": "not_ready", "detail": f"status is {it['status']}"}]})
        with ERP_WRITES:
            client = erp(role)
            bots = guarded(lambda: {client.uid(), erp("clerk").uid()})
            out = guarded(lambda: post_if_clean(item_id, res or {}, client, bots, policy, date.today(), x_asked_by))
            if it["status"] == "held":
                store.finish(item_id, "posted", {**(res or {}), "decision": "post", "bill_name": out["bill"], "bill_state": "posted"})
        log.info("posted from the desk", extra={"item": item_id, "status": "posted"})
        return out

    return api
