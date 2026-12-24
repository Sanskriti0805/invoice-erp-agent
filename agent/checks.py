"""The rules that decide whether an invoice may be posted. Plain code, no model.

`run_checks` takes the invoice as read, what the ERP says about the supplier and the purchase
order, and a policy. It returns a list of reasons. An empty list means "post it". Anything
else means "hold it for a person", and each reason says why in words a reviewer can act on.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal as D
from difflib import SequenceMatcher

from .normalise import Invoice


@dataclass
class Policy:
    # How far printed totals may be from recomputed ones before it counts as a mismatch.
    # 0.05 allows for rounding to five rappen.
    amount_tolerance: D = D("0.05")
    # How far a unit price may exceed the purchase order price, in percent.
    price_over_tolerance_pct: D = D("0")
    # May the invoice bill fewer units, a lower price, or only some of the order's lines?
    allow_under_billing: bool = False
    expected_tax_rate: D = D("8.1")
    line_match_threshold: float = 0.80
    supplier_match_threshold: float = 0.92


@dataclass
class PoLine:
    id: int
    description: str
    quantity: D
    unit_price: D
    qty_invoiced: D = D(0)
    product_id: int | None = None
    tax_ids: list[int] = field(default_factory=list)


@dataclass
class PurchaseOrder:
    id: int
    number: str
    supplier_id: int
    supplier_name: str
    order_date: date
    currency: str
    state: str
    lines: list[PoLine]
    bill_ids: list[int] = field(default_factory=list)


@dataclass
class Supplier:
    id: int
    name: str


@dataclass
class ErpFacts:
    """Everything the checks need from the ERP, looked up before they run."""
    supplier: Supplier | None = None
    po: PurchaseOrder | None = None
    same_number_bills: list[dict] = field(default_factory=list)   # bills with this supplier + number


@dataclass
class Reason:
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


def norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9äöüéèà]+", " ", s.lower()).strip()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, norm_name(a), norm_name(b)).ratio()


def match_supplier(name: str | None, suppliers: list[Supplier], threshold: float) -> Supplier | None:
    if not name:
        return None
    best = max(suppliers, key=lambda s: similarity(name, s.name), default=None)
    return best if best and similarity(name, best.name) >= threshold else None


def strip_sku(text: str) -> str:
    """Odoo shows order lines as '[SKU] Name'. Compare on the name only."""
    return re.sub(r"^\s*\[[^\]]+\]\s*", "", text)


def match_lines(inv: Invoice, po: PurchaseOrder, threshold: float) -> list[PoLine | None]:
    """For each invoice line, the purchase order line it bills, or None. Each PO line is used once."""
    free = list(po.lines)
    out: list[PoLine | None] = []
    for ln in inv.lines:
        best, score = None, 0.0
        for pl in free:
            s = similarity(ln.description or "", strip_sku(pl.description))
            if s > score:
                best, score = pl, s
        if best is not None and score >= threshold:
            free.remove(best)
            out.append(best)
        else:
            out.append(None)
    return out


def arithmetic(inv: Invoice, tol: D) -> list[str]:
    """What does not add up on the invoice itself."""
    out = []
    for i, ln in enumerate(inv.lines, 1):
        if None in (ln.quantity, ln.unit_price, ln.amount):
            continue
        if abs(ln.quantity * ln.unit_price - ln.amount) > tol:
            out.append(f"line {i}: {ln.quantity} x {ln.unit_price} is "
                       f"{ln.quantity * ln.unit_price:.2f}, invoice says {ln.amount}")
    amounts = [ln.amount for ln in inv.lines if ln.amount is not None]
    if inv.net_total is not None and len(amounts) == len(inv.lines) and inv.lines:
        if abs(sum(amounts) - inv.net_total) > tol:
            out.append(f"lines add up to {sum(amounts):.2f}, subtotal says {inv.net_total}")
    if None not in (inv.net_total, inv.tax_rate, inv.tax_amount):
        want = inv.net_total * inv.tax_rate / 100
        if abs(want - inv.tax_amount) > tol:
            out.append(f"{inv.tax_rate}% of {inv.net_total} is {want:.2f}, invoice says {inv.tax_amount}")
    if None not in (inv.net_total, inv.tax_amount, inv.gross_total):
        if abs(inv.net_total + inv.tax_amount - inv.gross_total) > tol:
            out.append(f"{inv.net_total} + {inv.tax_amount} is {inv.net_total + inv.tax_amount:.2f}, "
                       f"total says {inv.gross_total}")
    return out


def run_checks(inv: Invoice, reading_problems: list[str], facts: ErpFacts, policy: Policy,
               today: date, matched: list[PoLine | None] | None = None) -> list[Reason]:
    r: list[Reason] = []

    # 1. Was the invoice read reliably?
    for p in reading_problems:
        code, _, detail = p.partition(":")
        r.append(Reason(code, detail))
    for name in inv.unreadable:
        r.append(Reason("unreadable_field", name))

    # 2. Does the invoice agree with itself?
    for detail in arithmetic(inv, policy.amount_tolerance):
        r.append(Reason("arithmetic_mismatch", detail))
    if inv.tax_rate is not None and inv.tax_rate != policy.expected_tax_rate:
        r.append(Reason("tax_rate_unexpected", f"invoice uses {inv.tax_rate}%, expected {policy.expected_tax_rate}%"))

    # 3. Do we know the supplier, and have we seen this invoice before?
    if facts.supplier is None:
        r.append(Reason("supplier_not_found", f"no supplier in the ERP matches '{inv.supplier_name}'"))
    for bill in facts.same_number_bills:
        r.append(Reason("duplicate_invoice",
                        f"invoice number {inv.invoice_number} already exists as "
                        f"{bill.get('name') or 'a draft'} (id {bill['id']}, {bill.get('state')})"))

    # 4. Is there a purchase order, and is it this supplier's?
    po = facts.po
    if not inv.po_number:
        r.append(Reason("no_po_reference", "the invoice does not state a purchase order number"))
    elif po is None:
        r.append(Reason("po_not_found", f"purchase order {inv.po_number} is not in the ERP"))
    if po is None:
        return r

    if po.state not in ("purchase", "done"):
        r.append(Reason("po_not_confirmed", f"{po.number} is in state '{po.state}'"))
    if facts.supplier is not None and facts.supplier.id != po.supplier_id:
        r.append(Reason("supplier_mismatch",
                        f"{po.number} belongs to {po.supplier_name}, invoice is from {facts.supplier.name}"))
    if po.bill_ids and not facts.same_number_bills:
        r.append(Reason("po_already_billed", f"{po.number} already has bill id(s) {po.bill_ids}"))
    if inv.currency and inv.currency != po.currency:
        r.append(Reason("currency_mismatch", f"invoice in {inv.currency}, order in {po.currency}"))
    if inv.invoice_date:
        if inv.invoice_date < po.order_date:
            r.append(Reason("date_implausible", f"invoice dated {inv.invoice_date}, before the order ({po.order_date})"))
        elif inv.invoice_date > today:
            r.append(Reason("date_implausible", f"invoice dated {inv.invoice_date}, in the future"))

    # 5. Line by line against the order.
    matched = matched if matched is not None else match_lines(inv, po, policy.line_match_threshold)
    for i, (ln, pl) in enumerate(zip(inv.lines, matched), 1):
        if pl is None:
            r.append(Reason("line_not_on_po", f"line {i} '{ln.description}' is not on {po.number}"))
            continue
        if ln.quantity is not None:
            if ln.quantity > pl.quantity:
                r.append(Reason("quantity_over_po", f"line {i}: billed {ln.quantity}, ordered {pl.quantity}"))
            elif ln.quantity < pl.quantity and not policy.allow_under_billing:
                r.append(Reason("quantity_under_po", f"line {i}: billed {ln.quantity}, ordered {pl.quantity}"))
        if ln.unit_price is not None:
            limit = pl.unit_price * (1 + policy.price_over_tolerance_pct / 100)
            if ln.unit_price > limit:
                r.append(Reason("price_over_po", f"line {i}: billed at {ln.unit_price}, ordered at {pl.unit_price}"))
            elif ln.unit_price < pl.unit_price and not policy.allow_under_billing:
                r.append(Reason("price_under_po", f"line {i}: billed at {ln.unit_price}, ordered at {pl.unit_price}"))
    used = {id(pl) for pl in matched if pl is not None}
    if not policy.allow_under_billing:
        for pl in po.lines:
            if id(pl) not in used:
                r.append(Reason("po_line_not_invoiced", f"'{strip_sku(pl.description)}' on {po.number} is not on the invoice"))
    return r
