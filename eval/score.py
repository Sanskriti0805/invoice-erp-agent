"""Compare what the agent read with what is printed on the invoice (testset/truth.json)."""
from datetime import date
from decimal import Decimal as D

from agent.checks import norm_name, similarity
from agent.normalise import Invoice

HEADER_FIELDS = ["supplier_name", "invoice_number", "invoice_date", "po_number", "currency",
                 "net_total", "tax_rate", "tax_amount", "gross_total"]
LINE_FIELDS = ["line_count", "line_descriptions", "line_quantities", "line_unit_prices", "line_amounts"]
ALL_FIELDS = HEADER_FIELDS + LINE_FIELDS


def score_fields(inv: Invoice | None, truth: dict) -> dict[str, bool]:
    """field name -> was it read correctly. A missing reading scores False everywhere."""
    if inv is None:
        return {f: False for f in ALL_FIELDS}
    t = truth
    out = {
        "supplier_name": inv.supplier_name is not None and norm_name(inv.supplier_name) == norm_name(t["supplier_name"]),
        "invoice_number": inv.invoice_number == t["invoice_number"],
        "invoice_date": inv.invoice_date == date.fromisoformat(t["invoice_date"]),
        "po_number": inv.po_number == t["po_number"],
        "currency": inv.currency == t["currency"],
        "net_total": inv.net_total == D(t["net_total"]),
        "tax_rate": inv.tax_rate == D(t["tax_rate"]),
        "tax_amount": inv.tax_amount == D(t["tax_amount"]),
        "gross_total": inv.gross_total == D(t["gross_total"]),
    }
    tl = t["lines"]
    same_count = len(inv.lines) == len(tl)
    out["line_count"] = same_count
    pairs = list(zip(inv.lines, tl)) if same_count else []
    out["line_descriptions"] = same_count and all(similarity(a.description or "", b["description"]) >= 0.95 for a, b in pairs)
    out["line_quantities"] = same_count and all(a.quantity == D(b["quantity"]) for a, b in pairs)
    out["line_unit_prices"] = same_count and all(a.unit_price == D(b["unit_price"]) for a, b in pairs)
    out["line_amounts"] = same_count and all(a.amount == D(b["amount"]) for a, b in pairs)
    return out


def accuracy_table(rows: list[dict[str, bool]]) -> list[tuple[str, int, int]]:
    """[(field, correct, total)] over a list of score_fields results."""
    return [(f, sum(r[f] for r in rows), len(rows)) for f in ALL_FIELDS]
