"""PDF -> the fields printed on the invoice.

Two paths:
  text   the PDF has a text layer. The words are laid out as they sit on the page and the
         model reads that text. Every value it returns must then be found in the text.
  image  the PDF is a scan. The page is rendered to a picture and a vision model reads it.
         A separate OCR model transcribes the same picture, and every value the vision model
         returned must be found in that transcript: two different readers have to agree.
         (Without an OCR model, the scan is read twice at two sizes and the readings compared.)

The model only copies what is printed. It is never asked whether the invoice is correct.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .models import ModelError, OllamaModel, Usage

SCHEMA = {
    "type": "object",
    "properties": {
        "supplier_name": {"type": "string"},
        "invoice_number": {"type": "string"},
        "invoice_date": {"type": "string"},
        "po_number": {"type": ["string", "null"]},
        "currency": {"type": "string"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "quantity": {"type": "string"},
                    "unit_price": {"type": "string"},
                    "amount": {"type": "string"},
                },
                "required": ["description", "quantity", "unit_price", "amount"],
            },
        },
        "net_total": {"type": "string"},
        "tax_rate": {"type": "string"},
        "tax_amount": {"type": "string"},
        "gross_total": {"type": "string"},
    },
    "required": ["supplier_name", "invoice_number", "invoice_date", "po_number", "currency",
                 "lines", "net_total", "tax_rate", "tax_amount", "gross_total"],
}

PROMPT = """You are reading one supplier invoice. Copy the fields below exactly as they are printed.
Do not calculate, correct, translate or reformat anything. Invoices may be in English or German.

Fields:
- supplier_name: the company that issued the invoice (the seller). Not the company it is addressed to.
- invoice_number: the invoice's own number (German: Rechnungsnummer). Not a customer number,
  delivery note, VAT number, order number or bank reference.
- invoice_date: the date the invoice was issued, written exactly as printed. Not the due date.
- po_number: the buyer's purchase order number that the invoice refers to. It can be a labelled
  field (PO number, Order ref., Customer PO, Ihre Bestellung, Bestellnummer) or sit inside a
  sentence such as "Your order ... dated ..." or "Ihre Bestellung ... vom ...". Read the whole
  page for it before deciding. Only if the invoice shows no order number at all, use null.
- currency: the three-letter currency code.
- lines: one entry per invoice line, in order. description is the item text only, without the
  position number or article number; if it wraps over two lines, join them with a space.
  quantity, unit_price and amount exactly as printed.
- net_total: the total before tax.
- tax_rate: the VAT rate as printed, for example 8.1%.
- tax_amount: the VAT amount.
- gross_total: the final amount to pay, including tax.

Return JSON only."""


@dataclass
class Extraction:
    raw: dict | None                    # what the model returned, untouched
    mode: str                           # "text" or "image"
    page_text: str | None               # the text layer, when there is one
    problems: list[str] = field(default_factory=list)   # reasons to distrust the reading
    usage: Usage | None = None


def layout_text(page: pymupdf.Page) -> str:
    """The page's words as plain text, keeping rows and rough column positions."""
    rows: dict[int, list] = {}
    for x0, y0, x1, y1, word, *_ in page.get_text("words"):
        rows.setdefault(round((y0 + y1) / 2 / 3), []).append((x0, word))
    out = []
    for key in sorted(rows):
        line, col = "", 0
        for x0, word in sorted(rows[key]):
            target = int(x0 / 4.6)
            gap = max(1 if line else 0, target - col)
            line += " " * gap + word
            col = len(line)
        out.append(line.rstrip())
    return "\n".join(out)


def render_png(page: pymupdf.Page, dpi: int) -> bytes:
    return page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png")


def page_tiles(page: pymupdf.Page, dpi: int) -> list[bytes]:
    """Top and bottom of the page, overlapping. On a full page the OCR model sometimes skipped
    the whole header block; on two smaller pictures it did not."""
    r = page.rect
    clips = [pymupdf.Rect(0, 0, r.width, r.height * 0.36), pymupdf.Rect(0, r.height * 0.30, r.width, r.height)]
    return [page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, clip=c).tobytes("png") for c in clips]


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def ungrounded(raw: dict, page_text: str) -> list[str]:
    """Names of fields whose value does not appear in the page text."""
    hay = _squash(page_text)
    missing = []

    def check(name, value):
        if value is not None and _squash(str(value)) not in hay:
            missing.append(name)

    for name in ("supplier_name", "invoice_number", "invoice_date", "po_number",
                 "net_total", "tax_amount", "gross_total"):
        check(name, raw.get(name))
    for i, ln in enumerate(raw.get("lines") or [], 1):
        for name in ("quantity", "unit_price", "amount"):
            check(f"lines[{i}].{name}", ln.get(name))
    return missing


def _same_reading(a: dict, b: dict) -> list[str]:
    """Fields on which two readings of the same scan disagree."""
    diff = [k for k in ("invoice_number", "invoice_date", "po_number", "net_total",
                        "tax_amount", "gross_total") if _squash(str(a.get(k))) != _squash(str(b.get(k)))]
    la, lb = a.get("lines") or [], b.get("lines") or []
    if len(la) != len(lb):
        diff.append("lines")
    else:
        for i, (x, y) in enumerate(zip(la, lb), 1):
            for k in ("quantity", "unit_price", "amount"):
                if _squash(str(x.get(k))) != _squash(str(y.get(k))):
                    diff.append(f"lines[{i}].{k}")
    return diff


def extract(pdf_path: str | Path, text_model: OllamaModel, vision_model: OllamaModel,
            ocr_model: OllamaModel | None = None, dpis: tuple[int, int] = (130, 170)) -> Extraction:
    doc = pymupdf.open(pdf_path)
    page = doc[0]
    text = layout_text(page)
    try:
        if len(text.strip()) >= 80:                       # a real text layer
            raw, usage = text_model.read(f"{PROMPT}\n\nINVOICE TEXT:\n{text}", SCHEMA)
            problems = [f"value_not_in_document:{f}" for f in ungrounded(raw, text)]
            return Extraction(raw, "text", text, problems, usage)

        picture = render_png(page, dpis[1])
        if ocr_model is not None:
            raw, usage = vision_model.read(PROMPT, SCHEMA, picture)
            transcript = ""
            for tile in page_tiles(page, dpis[1]):
                part, usage2 = ocr_model.transcribe(tile)
                transcript += part + "\n"
                usage.add(usage2)
            problems = [f"scan_readers_disagree:{f}" for f in ungrounded(raw, transcript)]
            return Extraction(raw, "image", transcript, problems, usage)
        first, usage = vision_model.read(PROMPT, SCHEMA, render_png(page, dpis[0]))
        second, usage2 = vision_model.read(PROMPT, SCHEMA, picture)
        usage.add(usage2)
        problems = [f"scan_readings_disagree:{f}" for f in _same_reading(first, second)]
        return Extraction(second, "image", None, problems, usage)
    except ModelError as e:
        return Extraction(None, "text" if text.strip() else "image", text or None,
                          [f"model_error:{e}"], None)
    finally:
        doc.close()
