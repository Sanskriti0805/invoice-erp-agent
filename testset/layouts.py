"""Five invoice layouts drawn with reportlab.

Each supplier always uses the same layout, as real suppliers do. The layouts differ in the
things that make extraction hard: where the totals sit, how dates and numbers are written,
whether the purchase order is a labelled field or buried in a sentence, and which other
numbers (VAT id, customer number, delivery note, IBAN) are printed nearby.
"""
from datetime import date
from decimal import Decimal as D

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

W, H = A4

LABELS = {
    "en": {
        "invoice": "Invoice", "invoice_no": "Invoice no.", "date": "Date", "po": "PO number",
        "customer_no": "Customer no.", "delivery_note": "Delivery note", "due": "Due date",
        "pos": "Pos", "sku": "Item no.", "desc": "Description", "qty": "Qty",
        "unit_price": "Unit price", "amount": "Amount", "subtotal": "Subtotal",
        "vat": "VAT", "total": "Total", "bill_to": "Bill to", "terms": "Payment within 30 days net.",
        "order_sentence": "Your order {po} dated {po_date}.", "pcs": "pcs",
        "bank": "Bank details", "amount_due": "Amount due",
    },
    "de": {
        "invoice": "Rechnung", "invoice_no": "Rechnungsnummer", "date": "Rechnungsdatum",
        "po": "Ihre Bestellung", "customer_no": "Kundennummer", "delivery_note": "Lieferschein",
        "due": "Zahlbar bis", "pos": "Pos.", "sku": "Art.-Nr.", "desc": "Bezeichnung",
        "qty": "Menge", "unit_price": "Einzelpreis", "amount": "Betrag",
        "subtotal": "Zwischensumme", "vat": "MwSt", "total": "Gesamtbetrag",
        "bill_to": "Rechnungsadresse", "terms": "Zahlbar innert 30 Tagen netto.",
        "order_sentence": "Ihre Bestellung {po} vom {po_date}.", "pcs": "Stk",
        "bank": "Bankverbindung", "amount_due": "Zu zahlender Betrag",
    },
}

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def fmt_money(x: D, style: str) -> str:
    s = f"{x:,.2f}"
    if style == "ch":
        return s.replace(",", "'")
    if style == "plain":
        return s.replace(",", "")
    return s


def fmt_date(d: date, style: str) -> str:
    if style == "iso":
        return d.isoformat()
    if style == "dots":
        return d.strftime("%d.%m.%Y")
    if style == "slash":
        return d.strftime("%d/%m/%Y")
    if style == "d_mon_y":
        return f"{d.day} {MONTHS[d.month - 1][:3]} {d.year}"
    if style == "d_month_y":
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    raise ValueError(style)


def fmt_rate(rate: D) -> str:
    return f"{rate.normalize()}%"


def _bold(font: str) -> str:
    return {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold"}[font]


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if stringWidth(trial, font, size) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _ctx(inv: dict):
    s = inv["supplier"]
    L = LABELS[s["lang"]]
    money = lambda x: fmt_money(x, s["money"])
    dt = lambda d: fmt_date(d, s["date"])
    return s, L, money, dt


def _footer(c, s, L, font):
    c.setFont(font, 7.5)
    c.setFillGray(0.35)
    c.drawString(50, 42, f"{s['name']} · {s['street']} · {s['city']} · {s['vat']}")
    c.drawString(50, 32, f"{L['bank']}: IBAN {s['iban']}")
    c.setFillGray(0)


# --------------------------------------------------------------------------------------
# 1. classic: labelled fields top right, ruled table, totals bottom right
# --------------------------------------------------------------------------------------
def classic(c, inv):
    s, L, money, dt = _ctx(inv)
    f, fb = s["font"], _bold(s["font"])
    c.setFont(fb, 16); c.drawString(50, 790, s["name"])
    c.setFont(f, 9)
    c.drawString(50, 776, s["street"]); c.drawString(50, 765, f"{s['city']}, {s['country']}")
    c.drawString(50, 754, s["vat"])

    c.setFont(fb, 20); c.drawRightString(W - 50, 790, L["invoice"].upper())
    rows = [(L["invoice_no"], inv["number"]), (L["date"], dt(inv["date"])),
            (L["customer_no"], inv["buyer"]["customer_no"])]
    if inv["po_number"]:
        rows.append((L["po"], inv["po_number"]))
    rows.append((L["due"], dt(inv["due_date"])))
    y = 768
    for k, v in rows:
        c.setFont(f, 9); c.drawRightString(W - 150, y, f"{k}:")
        c.setFont(fb, 9); c.drawRightString(W - 50, y, v)
        y -= 13

    c.setFont(fb, 9); c.drawString(50, 700, L["bill_to"])
    c.setFont(f, 10)
    b = inv["buyer"]
    for i, t in enumerate([b["name"], b["street"], b["city"]]):
        c.drawString(50, 686 - 13 * i, t)

    y = 620
    cols = {"pos": 50, "desc": 80, "qty": 370, "unit": 455, "amt": W - 50}
    c.setFont(fb, 9)
    c.drawString(cols["pos"], y, L["pos"]); c.drawString(cols["desc"], y, L["desc"])
    c.drawRightString(cols["qty"], y, L["qty"]); c.drawRightString(cols["unit"], y, L["unit_price"])
    c.drawRightString(cols["amt"], y, f"{L['amount']} {inv['currency']}")
    c.line(50, y - 5, W - 50, y - 5)
    y -= 20
    c.setFont(f, 9)
    for i, ln in enumerate(inv["lines"], 1):
        c.drawString(cols["pos"], y, str(i)); c.drawString(cols["desc"], y, ln["description"])
        c.drawRightString(cols["qty"], y, str(ln["quantity"]))
        c.drawRightString(cols["unit"], y, money(ln["unit_price"]))
        c.drawRightString(cols["amt"], y, money(ln["amount"]))
        y -= 16
    c.line(50, y + 6, W - 50, y + 6)
    y -= 14
    for k, v, bold in [(L["subtotal"], inv["net"], False),
                       (f"{L['vat']} {fmt_rate(inv['tax_rate'])}", inv["tax_amount"], False),
                       (f"{L['total']} {inv['currency']}", inv["gross"], True)]:
        c.setFont(fb if bold else f, 10 if bold else 9)
        c.drawRightString(cols["unit"], y, k); c.drawRightString(cols["amt"], y, money(v))
        y -= 15
    c.setFont(f, 9); c.drawString(50, y - 20, L["terms"])
    _footer(c, s, L, f)


# --------------------------------------------------------------------------------------
# 2. rechnung: German letter style, address window left, reference line, totals block
# --------------------------------------------------------------------------------------
def rechnung(c, inv):
    s, L, money, dt = _ctx(inv)
    f, fb = s["font"], _bold(s["font"])
    c.setFont(fb, 13); c.drawString(60, 800, s["name"])
    c.setFont(f, 8); c.drawString(60, 788, f"{s['street']}, {s['city']}")
    c.line(60, 782, W - 60, 782)

    c.setFont(f, 7); c.drawString(60, 740, f"{s['name']}, {s['street']}, {s['city']}")
    c.setFont(f, 10.5)
    b = inv["buyer"]
    for i, t in enumerate([b["name"], b["street"], b["city"]]):
        c.drawString(60, 724 - 14 * i, t)

    c.setFont(fb, 15); c.drawString(60, 640, f"{L['invoice']} {inv['number']}")
    ref = [(L["date"], dt(inv["date"])), (L["customer_no"], inv["buyer"]["customer_no"]),
           (L["delivery_note"], inv["delivery_note"])]
    if inv["po_number"]:
        ref.insert(1, (L["po"], inv["po_number"]))
    x = 60
    for k, v in ref:
        c.setFont(f, 7.5); c.drawString(x, 618, k)
        c.setFont(f, 9.5); c.drawString(x, 606, v)
        x += 122

    y = 570
    c.setFont(fb, 9)
    c.drawString(60, y, L["pos"]); c.drawString(90, y, L["sku"]); c.drawString(150, y, L["desc"])
    c.drawRightString(395, y, L["qty"]); c.drawRightString(465, y, L["unit_price"])
    c.drawRightString(W - 60, y, L["amount"])
    c.line(60, y - 4, W - 60, y - 4)
    y -= 18
    c.setFont(f, 9)
    for i, ln in enumerate(inv["lines"], 1):
        c.drawString(60, y, f"{i:02d}"); c.drawString(90, y, ln["sku"])
        c.drawString(150, y, ln["description"])
        c.drawRightString(395, y, f"{ln['quantity']} {L['pcs']}")
        c.drawRightString(465, y, money(ln["unit_price"]))
        c.drawRightString(W - 60, y, money(ln["amount"]))
        y -= 15
    c.line(60, y + 5, W - 60, y + 5)
    y -= 12
    c.setFont(f, 9.5)
    c.drawString(330, y, L["subtotal"]); c.drawRightString(W - 60, y, money(inv["net"])); y -= 14
    c.drawString(330, y, f"{L['vat']} {fmt_rate(inv['tax_rate'])}")
    c.drawRightString(W - 60, y, money(inv["tax_amount"])); y -= 6
    c.line(330, y, W - 60, y); y -= 14
    c.setFont(fb, 10.5)
    c.drawString(330, y, f"{L['total']} {inv['currency']}")
    c.drawRightString(W - 60, y, money(inv["gross"]))
    c.setFont(f, 9); c.drawString(60, y - 40, f"{L['terms']} {L['due']}: {dt(inv['due_date'])}")
    _footer(c, s, L, f)


# --------------------------------------------------------------------------------------
# 3. metabox: boxed meta block on the right, PO only inside a sentence, article numbers
# --------------------------------------------------------------------------------------
def metabox(c, inv):
    s, L, money, dt = _ctx(inv)
    f, fb = s["font"], _bold(s["font"])
    c.setFont(fb, 14); c.drawString(50, 795, s["name"])
    c.setFont(f, 9); c.drawString(50, 782, f"{s['street']} · {s['city']}")

    c.rect(360, 690, W - 410, 110)
    meta = [(L["invoice"], ""), (L["invoice_no"], inv["number"]), (L["date"], dt(inv["date"])),
            (L["customer_no"], inv["buyer"]["customer_no"]),
            (L["delivery_note"], inv["delivery_note"]), (s["vat"].split()[-1], s["vat"].rsplit(" ", 1)[0])]
    y = 785
    for k, v in meta:
        if not v:
            c.setFont(fb, 12); c.drawString(368, y, k.upper())
        else:
            c.setFont(f, 8.5); c.drawString(368, y, k)
            c.setFont(fb, 8.5); c.drawRightString(W - 58, y, v)
        y -= 16

    c.setFont(f, 10)
    b = inv["buyer"]
    for i, t in enumerate([b["name"], b["street"], b["city"]]):
        c.drawString(50, 740 - 13 * i, t)

    y = 660
    c.setFont(f, 9.5)
    if inv["po_number"]:
        c.drawString(50, y, L["order_sentence"].format(po=inv["po_number"], po_date=dt(inv["po_date"])))
    y -= 30
    c.setFillGray(0.9); c.rect(50, y - 5, W - 100, 16, stroke=0, fill=1); c.setFillGray(0)
    c.setFont(fb, 8.5)
    c.drawString(55, y, L["sku"]); c.drawString(125, y, L["desc"])
    c.drawRightString(390, y, L["qty"]); c.drawRightString(460, y, L["unit_price"])
    c.drawRightString(W - 55, y, f"{L['amount']} ({inv['currency']})")
    y -= 19
    c.setFont(f, 9)
    for ln in inv["lines"]:
        c.drawString(55, y, ln["sku"]); c.drawString(125, y, ln["description"])
        c.drawRightString(390, y, str(ln["quantity"]))
        c.drawRightString(460, y, money(ln["unit_price"]))
        c.drawRightString(W - 55, y, money(ln["amount"]))
        y -= 15
    y -= 10
    c.rect(340, y - 44, W - 390, 54)
    rows = [(L["subtotal"], inv["net"], f), (f"{L['vat']} {fmt_rate(inv['tax_rate'])}", inv["tax_amount"], f),
            (f"{L['total']} {inv['currency']}", inv["gross"], fb)]
    yy = y - 4
    for k, v, font in rows:
        c.setFont(font, 9.5); c.drawString(348, yy, k); c.drawRightString(W - 58, yy, money(v))
        yy -= 15
    c.setFont(f, 9); c.drawString(50, y - 70, f"{L['terms']} {L['due']}: {dt(inv['due_date'])}.")
    _footer(c, s, L, f)


# --------------------------------------------------------------------------------------
# 4. minimal: monospaced, no rules, labels differ from the others, totals in a text block
# --------------------------------------------------------------------------------------
def minimal(c, inv):
    s, L, money, dt = _ctx(inv)
    f, fb = s["font"], _bold(s["font"])
    c.setFont(fb, 11); c.drawString(50, 800, s["name"].upper())
    c.setFont(f, 9)
    c.drawString(50, 788, f"{s['street']}, {s['city']}")
    c.drawString(50, 776, f"VAT reg. {s['vat'].rsplit(' ', 1)[0]}")

    b = inv["buyer"]
    c.drawString(50, 740, "To:")
    for i, t in enumerate([b["name"], b["street"], b["city"]]):
        c.drawString(85, 740 - 12 * i, t)

    y = 690
    head = [("Document no.", inv["number"]), ("Issued", dt(inv["date"])),
            ("Account", inv["buyer"]["customer_no"])]
    if inv["po_number"]:
        head.append(("Order ref.", inv["po_number"]))
    head.append(("Shipment", inv["delivery_note"]))
    for k, v in head:
        c.drawString(50, y, f"{k:<14}{v}"); y -= 12

    y -= 18
    c.setFont(fb, 9)
    c.drawString(50, y, f"{'Item':<44}{'Qty':>6}{'Price':>12}{'Total':>14}")
    y -= 14
    c.setFont(f, 9)
    for ln in inv["lines"]:
        c.drawString(50, y, f"{ln['description'][:43]:<44}{ln['quantity']:>6}"
                            f"{money(ln['unit_price']):>12}{money(ln['amount']):>14}")
        y -= 13
    y -= 12
    c.drawString(50, y, f"{'Net ' + inv['currency']:<62}{money(inv['net']):>14}"); y -= 13
    c.drawString(50, y, f"{'VAT ' + fmt_rate(inv['tax_rate']):<62}{money(inv['tax_amount']):>14}"); y -= 13
    c.setFont(fb, 9)
    c.drawString(50, y, f"{'TOTAL ' + inv['currency']:<62}{money(inv['gross']):>14}")
    c.setFont(f, 9)
    c.drawString(50, y - 36, f"Please pay by {dt(inv['due_date'])}. IBAN {s['iban']}")


# --------------------------------------------------------------------------------------
# 5. qtyfirst: quantity column first, long wrapped descriptions, "Amount due", bank box
# --------------------------------------------------------------------------------------
def qtyfirst(c, inv):
    s, L, money, dt = _ctx(inv)
    f, fb = s["font"], _bold(s["font"])
    c.setFillGray(0.15); c.rect(0, 770, W, 72, stroke=0, fill=1)
    c.setFillGray(1); c.setFont(fb, 18); c.drawString(45, 800, s["name"])
    c.setFont(f, 9); c.drawString(45, 785, f"{s['street']}, {s['city']}  |  {s['vat']}")
    c.setFillGray(0)

    b = inv["buyer"]
    c.setFont(fb, 8); c.drawString(45, 745, L["bill_to"].upper())
    c.setFont(f, 10)
    for i, t in enumerate([b["name"], b["street"], b["city"]]):
        c.drawString(45, 731 - 13 * i, t)

    x = 330
    c.setFont(fb, 13); c.drawString(x, 745, f"{L['invoice']} {inv['number']}")
    rows = [("Invoice date", dt(inv["date"])), ("Payment due", dt(inv["due_date"])),
            ("Your account", inv["buyer"]["customer_no"]), ("Despatch note", inv["delivery_note"])]
    if inv["po_number"]:
        rows.insert(2, ("Customer PO", inv["po_number"]))
    y = 728
    for k, v in rows:
        c.setFont(f, 9); c.drawString(x, y, k); c.drawString(x + 95, y, v); y -= 12

    y = 640
    c.setFont(fb, 9)
    c.drawString(45, y, L["qty"]); c.drawString(85, y, "Part"); c.drawString(150, y, L["desc"])
    c.drawRightString(470, y, "Each"); c.drawRightString(W - 45, y, f"Line total {inv['currency']}")
    c.line(45, y - 5, W - 45, y - 5)
    y -= 20
    for ln in inv["lines"]:
        c.setFont(f, 9)
        c.drawString(45, y, str(ln["quantity"])); c.drawString(85, y, ln["sku"])
        c.drawRightString(470, y, money(ln["unit_price"]))
        c.drawRightString(W - 45, y, money(ln["amount"]))
        for part in _wrap(ln["description"], f, 9, 250):
            c.drawString(150, y, part); y -= 11
        y -= 7
    c.line(45, y + 8, W - 45, y + 8)
    y -= 10
    c.setFont(f, 9.5)
    c.drawRightString(470, y, "Goods total"); c.drawRightString(W - 45, y, money(inv["net"])); y -= 14
    c.drawRightString(470, y, f"VAT at {fmt_rate(inv['tax_rate'])}")
    c.drawRightString(W - 45, y, money(inv["tax_amount"])); y -= 18
    c.setFont(fb, 11)
    c.drawRightString(470, y, f"{L['amount_due']} {inv['currency']}")
    c.drawRightString(W - 45, y, money(inv["gross"]))

    c.rect(45, 60, 250, 46)
    c.setFont(fb, 8); c.drawString(52, 92, L["bank"])
    c.setFont(f, 8); c.drawString(52, 80, f"IBAN {s['iban']}")
    c.drawString(52, 69, f"Reference {inv['number'].replace('-', '')}{inv['buyer']['customer_no'][2:]}")


LAYOUTS = {"classic": classic, "rechnung": rechnung, "metabox": metabox,
           "minimal": minimal, "qtyfirst": qtyfirst}


def draw_invoice(path: str, inv: dict) -> None:
    c = canvas.Canvas(path, pagesize=A4, invariant=1)  # invariant: same bytes on every build
    c.setTitle("Invoice"); c.setAuthor("synthetic test data")
    LAYOUTS[inv["supplier"]["layout"]](c, inv)
    c.showPage()
    c.save()
