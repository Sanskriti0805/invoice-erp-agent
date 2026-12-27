"""An in-memory stand-in for Odoo, with the same methods as agent.erp.Odoo and the same refusals per
role that the real one gives (checked against a live Odoo 20 in tests/test_live_odoo.py)."""
import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal as D
from pathlib import Path

from agent.checks import PoLine, PurchaseOrder, Supplier
from agent.erp import OdooError, marker_text

ROOT = Path(__file__).resolve().parent.parent
MASTER = json.loads((ROOT / "data" / "master.json").read_text("utf-8"))
TRUTH = json.loads((ROOT / "testset" / "truth.json").read_text("utf-8"))
UIDS = {"reader": 11, "clerk": 12, "poster": 13}
A_PERSON = 2


class FakeDb:
    def __init__(self):
        self.suppliers = [Supplier(i, s["name"]) for i, s in enumerate(MASTER["suppliers"], 1)]
        by_key = {s["key"]: self.suppliers[i] for i, s in enumerate(MASTER["suppliers"])}
        sku = {}
        self.orders, n = {}, 0
        for i, p in enumerate(MASTER["purchase_orders"], 1):
            lines = []
            for ln in p["lines"]:
                n += 1
                lines.append(PoLine(n, f"[{ln['sku']}] {ln['description']}", D(ln["quantity"]), D(ln["unit_price"]),
                                    product_id=sku.setdefault(ln["sku"], len(sku) + 1), tax_ids=[1]))
            s = by_key[p["supplier"]]
            self.orders[p["number"]] = PurchaseOrder(i, p["number"], s.id, s.name, date.fromisoformat(p["date"]),
                                                     "CHF", "purchase", lines)
        self.bills: dict[int, dict] = {}


class FakeOdoo:
    def __init__(self, db: FakeDb, role: str = "poster"):
        self.db, self.role, self.calls, self.seconds = db, role, 0, 0.0

    def _may(self, *roles):
        if self.role not in roles:
            raise OdooError(403, "AccessError", f"{self.role} may not do this")

    def uid(self): return UIDS[self.role]
    def suppliers(self): return self.db.suppliers
    def reviewer_id(self, login): return A_PERSON

    def purchase_order(self, number):
        po = self.db.orders.get(number)
        if po is None:
            return None
        bills = [i for i, b in self.db.bills.items() if b["origin"] == number and b["state"] != "cancel"]
        return PurchaseOrder(**{**po.__dict__, "bill_ids": bills, "lines": list(po.lines)})

    def bills_with_number(self, supplier_id, number):
        return [self.bill(i) for i, b in self.db.bills.items()
                if b["supplier"] == supplier_id and b["ref"] == number and b["state"] != "cancel"]

    def bill(self, bill_id):
        b = self.db.bills[bill_id]
        net = sum((D(str(q)) * D(str(p)) for q, p in b["lines"]), D(0)).quantize(D("0.01"), ROUND_HALF_UP)
        tax = (net * D("0.081")).quantize(D("0.01"), ROUND_HALF_UP)
        return {"id": bill_id, "name": b["name"], "state": b["state"], "ref": b["ref"], "amount_untaxed": float(net),
                "amount_tax": float(tax), "amount_total": float(net + tax), "activity_ids": list(b["todos"])}

    def bill_by_marker(self, marker):
        return next((self.bill(i) for i, b in self.db.bills.items() if b["marker"] == marker_text(marker)), None)

    def last_editor(self, bill_id): return self.db.bills[bill_id]["editor"]

    def create_draft_bill(self, inv, supplier, po, matched, marker=None):
        self._may("clerk", "poster")
        i = len(self.db.bills) + 1
        self.db.bills[i] = {"name": False, "state": "draft", "ref": inv.invoice_number, "supplier": supplier.id if supplier else None,
                            "origin": po.number if po else None, "marker": marker_text(marker) if marker else None,
                            "lines": [(ln.quantity or 0, ln.unit_price or 0) for ln in inv.lines], "editor": self.uid(),
                            "todos": [], "notes": [], "files": []}
        return i

    def rewrite_draft(self, bill_id, inv, supplier, po, matched):
        self._may("clerk", "poster")
        self.db.bills[bill_id].update(supplier=supplier.id, origin=po.number, editor=self.uid(),
                                      lines=[(ln.quantity, ln.unit_price) for ln in inv.lines])

    def attach_pdf(self, bill_id, pdf): self._may("clerk", "poster"); self.db.bills[bill_id]["files"].append(Path(pdf).name)
    def has_attachment(self, bill_id, name): return name in self.db.bills[bill_id]["files"]
    def note(self, bill_id, html): self._may("clerk", "poster"); self.db.bills[bill_id]["notes"].append(html)
    def has_note(self, bill_id, text): return any(text in n for n in self.db.bills[bill_id]["notes"])
    def todo(self, bill_id, summary, reviewer): self._may("clerk", "poster"); self.db.bills[bill_id]["todos"].append(summary)
    def close_todos(self, bill_id, feedback): self.db.bills[bill_id]["todos"].clear()

    def post_bill(self, bill_id):
        self._may("poster")
        b = self.db.bills[bill_id]
        assert b["state"] == "draft"
        b.update(state="posted", name=f"BILL/{bill_id:04d}")


class RecordedModel:
    """Plays back what a real model returned earlier. As the OCR reader it "sees" the same values."""
    def __init__(self, raw: dict): self.name, self.raw = "recorded", raw

    def read(self, prompt, schema, image_png=None):
        from agent.models import Usage
        return json.loads(json.dumps(self.raw)), Usage("recorded")

    def transcribe(self, image_png, prompt=""):
        from agent.models import Usage
        vals = [str(v) for v in self.raw.values() if not isinstance(v, list)]
        vals += [str(v) for ln in self.raw["lines"] for v in ln.values()]
        return "\n".join(vals), Usage("recorded")
