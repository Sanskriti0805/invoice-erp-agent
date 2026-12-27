"""The only file that knows Odoo.

Talks to Odoo 20 through its JSON-2 API (POST /json/2/<model>/<method>, bearer API key).
Everything it returns is one of the plain dataclasses from checks.py, so the rest of the agent
never sees an Odoo record. These functions are also the natural tools for an MCP server later.

One thing to know: every JSON-2 call is its own database transaction. There is no way to wrap
"create the bill, attach the PDF, post it" in one. So the order of calls is chosen so that a
crash at any point leaves a draft bill, never a posted one that nobody checked.
"""
import base64
import os
import time
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import requests

from .checks import PoLine, PurchaseOrder, Supplier
from .normalise import Invoice


def read_api_key() -> str:
    """From a mounted secret file if there is one (so a rotated key is picked up), else the environment."""
    path = os.environ.get("ODOO_API_KEY_FILE")
    if path:
        key = Path(path).read_text("utf-8").strip()
        if not key:
            raise OdooError(401, "no_api_key", f"{path} is empty: the API key has not been issued yet")
        return key
    return os.environ["ODOO_API_KEY"]


def marker_text(marker: str) -> str:
    return f"invoice-agent item {marker}"


class OdooError(RuntimeError):
    def __init__(self, status: int, name: str, message: str):
        super().__init__(f"Odoo {status} {name}: {message}")
        self.status, self.name, self.message = status, name, message

    @property
    def transient(self) -> bool:
        """Unreachable, a server-side failure, or a rejected key: the same call may work later
        (a key can be rotated). Anything else is the ERP saying no to this request."""
        return self.status == 0 or self.status >= 500 or self.status in (401, 403)


class Odoo:
    def __init__(self, url: str | None = None, db: str | None = None, api_key: str | None = None,
                 retries: int = 3):
        self.url = (url or os.environ["ODOO_URL"]).rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"bearer {api_key or read_api_key()}",
            "X-Odoo-Database": db or os.environ["ODOO_DB"],
            "User-Agent": "invoice-erp-agent",
        })
        self.retries = retries
        self.calls = 0
        self.seconds = 0.0
        self._suppliers: list[Supplier] | None = None
        self._uid: int | None = None

    # -- transport ---------------------------------------------------------------------
    def call(self, model: str, method: str, ids: list[int] | None = None, **params):
        body = dict(params)
        if ids is not None:
            body["ids"] = ids
        last: Exception | None = None
        for attempt in range(self.retries):
            t0 = time.perf_counter()
            try:
                r = self.session.post(f"{self.url}/json/2/{model}/{method}", json=body, timeout=60)
            except requests.RequestException as e:        # ERP down or restarting: wait and retry
                last = e
                time.sleep(2 ** attempt)
                continue
            finally:
                self.calls += 1
                self.seconds += time.perf_counter() - t0
            if r.status_code == 200:
                return r.json()
            try:
                err = r.json()
            except ValueError:
                err = {"name": "http", "message": r.text[:300]}
            if r.status_code >= 500 and "SerializationFailure" in str(err.get("name")):
                last = OdooError(r.status_code, err.get("name", ""), err.get("message", ""))
                time.sleep(2 ** attempt)                  # two writers collided: retry
                continue
            raise OdooError(r.status_code, err.get("name", ""), str(err.get("message", "")))
        raise OdooError(0, "unreachable", f"gave up after {self.retries} attempts: {last}")

    # -- reads -------------------------------------------------------------------------
    def suppliers(self) -> list[Supplier]:
        if self._suppliers is None:
            rows = self.call("res.partner", "search_read",
                             domain=[["supplier_rank", ">", 0]], fields=["name"])
            self._suppliers = [Supplier(r["id"], r["name"]) for r in rows]
        return self._suppliers

    def purchase_order(self, number: str) -> PurchaseOrder | None:
        rows = self.call("purchase.order", "search_read", domain=[["name", "=", number]],
                         fields=["name", "partner_id", "date_order", "currency_id", "state",
                                 "order_line", "invoice_ids"])
        if not rows:
            return None
        po = rows[0]
        lines = self.call("purchase.order.line", "read", ids=po["order_line"],
                          fields=["name", "product_id", "product_qty", "price_unit", "qty_invoiced",
                                  "tax_ids", "display_type"])
        return PurchaseOrder(
            id=po["id"], number=po["name"], supplier_id=po["partner_id"][0],
            supplier_name=po["partner_id"][1], order_date=date.fromisoformat(po["date_order"][:10]),
            currency=po["currency_id"][1], state=po["state"], bill_ids=po["invoice_ids"],
            # In Odoo 20 a line's own text is empty unless the product has a purchase note,
            # so the product's display name ("[SKU] Name") is the description.
            lines=[PoLine(id=ln["id"],
                          description=ln["name"] or (ln["product_id"][1] if ln["product_id"] else ""),
                          quantity=D(str(ln["product_qty"])),
                          unit_price=D(str(ln["price_unit"])), qty_invoiced=D(str(ln["qty_invoiced"])),
                          product_id=ln["product_id"][0] if ln["product_id"] else None,
                          tax_ids=ln["tax_ids"])
                   for ln in lines if not ln["display_type"]],
        )

    def bills_with_number(self, supplier_id: int, invoice_number: str) -> list[dict]:
        """Vendor bills, draft or posted, from this supplier with this invoice number."""
        return self.call("account.move", "search_read",
                         domain=[["move_type", "=", "in_invoice"], ["partner_id", "=", supplier_id],
                                 ["ref", "=", invoice_number], ["state", "!=", "cancel"]],
                         fields=["name", "state", "ref", "amount_total"])

    def bill(self, bill_id: int) -> dict:
        return self.call("account.move", "read", ids=[bill_id],
                         fields=["name", "state", "ref", "amount_untaxed", "amount_tax", "amount_total"])[0]

    # -- writes ------------------------------------------------------------------------
    @staticmethod
    def _bill_lines(inv: Invoice, matched: list[PoLine | None] | None) -> list:
        lines = []
        for i, ln in enumerate(inv.lines):
            pl = matched[i] if matched else None
            vals = {"name": ln.description or "(unreadable line)",
                    "quantity": float(ln.quantity or 0), "price_unit": float(ln.unit_price or 0)}
            if pl is not None:
                vals["purchase_line_id"] = pl.id
                if pl.product_id:
                    vals["product_id"] = pl.product_id
                vals["tax_ids"] = [[6, 0, pl.tax_ids]]
            lines.append([0, 0, vals])
        return lines

    def rewrite_draft(self, bill_id: int, inv: Invoice, supplier: Supplier, po: PurchaseOrder,
                      matched: list[PoLine | None]) -> None:
        """Make a draft say exactly what was just checked, with every line linked to the order.
        Needed when the order only became available after the draft was created."""
        self.call("account.move", "write", ids=[bill_id], vals={
            "partner_id": supplier.id, "invoice_origin": po.number,
            "invoice_line_ids": [[5, 0, 0]] + self._bill_lines(inv, matched)})

    def last_editor(self, bill_id: int) -> int:
        return self.call("account.move", "read", ids=[bill_id], fields=["write_uid"])[0]["write_uid"][0]

    def uid(self) -> int:
        if self._uid is None:
            self._uid = self.ping()["uid"]
        return self._uid

    def close_todos(self, bill_id: int, feedback: str) -> None:
        self.call("account.move", "activity_feedback", ids=[bill_id],
                  act_type_xmlids=["mail.mail_activity_data_todo"], feedback=feedback)

    def create_draft_bill(self, inv: Invoice, supplier: Supplier | None, po: PurchaseOrder | None,
                          matched: list[PoLine | None] | None, marker: str | None = None) -> int:
        """A draft vendor bill holding whatever was read. Lines matched to the order are linked to it.

        `marker` is written into the bill's notes field so that, after a crash, the agent can find
        the bill it had started for this invoice instead of creating a second one."""
        lines = self._bill_lines(inv, matched)
        vals = {"move_type": "in_invoice", "invoice_line_ids": lines}
        if supplier:
            vals["partner_id"] = supplier.id
        if inv.invoice_number:
            vals["ref"] = inv.invoice_number
        if inv.invoice_date:
            vals["invoice_date"] = inv.invoice_date.isoformat()
        if po:
            vals["invoice_origin"] = po.number
        if marker:
            vals["narration"] = f"<p>{marker_text(marker)}</p>"
        return self.call("account.move", "create", vals_list=[vals])[0]

    def bill_by_marker(self, marker: str) -> dict | None:
        """The bill this agent already started for a given queue item, if any."""
        rows = self.call("account.move", "search_read",
                         domain=[["move_type", "=", "in_invoice"], ["narration", "ilike", marker_text(marker)]],
                         fields=["name", "state", "ref", "amount_total", "activity_ids"], order="id", limit=1)
        return rows[0] if rows else None

    def has_attachment(self, bill_id: int, filename: str) -> bool:
        return bool(self.call("ir.attachment", "search_count",
                              domain=[["res_model", "=", "account.move"], ["res_id", "=", bill_id],
                                      ["name", "=", filename]]))

    def has_note(self, bill_id: int, text: str) -> bool:
        return bool(self.call("mail.message", "search_count",
                              domain=[["model", "=", "account.move"], ["res_id", "=", bill_id],
                                      ["body", "ilike", text]]))

    def ping(self) -> dict:
        """One authenticated call that needs the database: proof the whole path works."""
        return self.call("res.users", "context_get")

    def attach_pdf(self, bill_id: int, pdf_path: str | Path) -> int:
        p = Path(pdf_path)
        return self.call("ir.attachment", "create", vals_list=[{
            "name": p.name, "raw": base64.b64encode(p.read_bytes()).decode(),   # Odoo 20 rejects "datas" here
            "res_model": "account.move", "res_id": bill_id}])[0]

    def note(self, bill_id: int, html: str) -> None:
        self.call("account.move", "message_post", ids=[bill_id], body=html, body_is_html=True,
                  message_type="comment", subtype_xmlid="mail.mt_note")

    def todo(self, bill_id: int, summary: str, reviewer_id: int) -> None:
        self.call("account.move", "activity_schedule", ids=[bill_id],
                  act_type_xmlid="mail.mail_activity_data_todo", summary=summary, user_id=reviewer_id)

    def post_bill(self, bill_id: int) -> None:
        self.call("account.move", "action_post", ids=[bill_id])

    def reviewer_id(self, login: str) -> int:
        rows = self.call("res.users", "search_read", domain=[["login", "=", login]], fields=["login"])
        if not rows:
            raise OdooError(404, "reviewer", f"no user with login {login}")
        return rows[0]["id"]
