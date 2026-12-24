"""Turn what the model copied off the page into numbers and dates.

The model is asked to copy values exactly as printed. Converting "1'234.50" or "03.12.2026"
is done here, in code, so the conversion rule is written down once and behaves the same
every time.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTHS.update({"mär": 3, "mai": 5, "okt": 10, "dez": 12})


def parse_amount(s) -> Decimal | None:
    """'1,234.50' / "1'234.50" / '1 234.50' / '1.234,50' / 'CHF 12.00' -> Decimal."""
    if s is None:
        return None
    t = re.sub(r"[^\d,.\-'’ ]", "", str(s)).strip().replace("'", "").replace("’", "").replace(" ", "")
    if not t or not re.search(r"\d", t):
        return None
    if "," in t and "." in t:                      # the last separator is the decimal one
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:                                  # '12,50' is decimal; '1,234' is thousands
        head, _, tail = t.rpartition(",")
        t = f"{head}.{tail}" if len(tail) in (1, 2) else t.replace(",", "")
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def parse_quantity(s) -> Decimal | None:
    """'12', '12 pcs', '9 Stk' -> Decimal."""
    if s is None:
        return None
    m = re.match(r"\s*([\d.,'’]+)", str(s))
    return parse_amount(m.group(1)) if m else None


def parse_percent(s) -> Decimal | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)", str(s or ""))
    return Decimal(m.group(1).replace(",", ".")) if m else None


def parse_date(s) -> date | None:
    """ISO, or day-first. The buyer is Swiss, so 03/12/2026 is 3 December, never 12 March."""
    if not s:
        return None
    t = str(s).strip()
    try:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", t)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
        m = re.fullmatch(r"(\d{1,2})\.?\s+([A-Za-zä]+)\.?,?\s+(\d{4})", t)
        if m and m[2][:3].lower() in MONTHS:
            return date(int(m[3]), MONTHS[m[2][:3].lower()], int(m[1]))
    except ValueError:
        return None
    return None


def clean_text(s) -> str | None:
    if s is None:
        return None
    t = re.sub(r"\s+", " ", str(s)).strip()
    return t or None


def clean_po(s) -> str | None:
    t = clean_text(s)
    if not t or t.lower() in {"null", "none", "n/a", "-", "not stated"}:
        return None
    return t


@dataclass
class Line:
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None


@dataclass
class Invoice:
    supplier_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    po_number: str | None
    currency: str | None
    lines: list[Line]
    net_total: Decimal | None
    tax_rate: Decimal | None
    tax_amount: Decimal | None
    gross_total: Decimal | None
    unreadable: list[str] = field(default_factory=list)   # fields that would not parse


def normalise(raw: dict) -> Invoice:
    bad: list[str] = []

    def need(name, value):
        if value is None:
            bad.append(name)
        return value

    lines = []
    for i, ln in enumerate(raw.get("lines") or [], 1):
        lines.append(Line(
            description=need(f"lines[{i}].description", clean_text(ln.get("description"))),
            quantity=need(f"lines[{i}].quantity", parse_quantity(ln.get("quantity"))),
            unit_price=need(f"lines[{i}].unit_price", parse_amount(ln.get("unit_price"))),
            amount=need(f"lines[{i}].amount", parse_amount(ln.get("amount"))),
        ))
    if not lines:
        bad.append("lines")
    currency = clean_text(raw.get("currency"))
    return Invoice(
        supplier_name=need("supplier_name", clean_text(raw.get("supplier_name"))),
        invoice_number=need("invoice_number", clean_text(raw.get("invoice_number"))),
        invoice_date=need("invoice_date", parse_date(raw.get("invoice_date"))),
        po_number=clean_po(raw.get("po_number")),          # a missing PO is a finding, not a parse error
        currency=need("currency", currency.upper() if currency else None),
        lines=lines,
        net_total=need("net_total", parse_amount(raw.get("net_total"))),
        tax_rate=need("tax_rate", parse_percent(raw.get("tax_rate"))),
        tax_amount=need("tax_amount", parse_amount(raw.get("tax_amount"))),
        gross_total=need("gross_total", parse_amount(raw.get("gross_total"))),
        unreadable=bad,
    )
