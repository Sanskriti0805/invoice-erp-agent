"""Build the fixed test set: master data, 60 invoice PDFs and the answer file.

    python -m testset.generate

Writes
    data/master.json          suppliers, products, purchase orders (what gets seeded into Odoo)
    testset/practice/P01..    10 invoices for tuning prompts and rules
    testset/invoices/T001..   50 invoices used only for measured runs
    testset/truth.json        what is printed on each invoice, and what the agent should do

Everything comes from one seed, so the same command rebuilds the same set.
File names carry no hint of the category.
"""
import io
import json
import random
from copy import deepcopy
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal as D
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

from .catalog import BUYER, CURRENCY, SUPPLIERS, TAX_RATE, UNKNOWN_SUPPLIER
from .layouts import draw_invoice

SEED = 20261225
ROOT = Path(__file__).resolve().parent.parent
CENT = D("0.01")

# category -> (count in the measured set, count in the practice set)
MIX = {
    "clean": (30, 5),
    "scan": (3, 1),            # clean content, but an image with no text layer
    "arithmetic": (4, 1),      # totals or tax do not add up
    "duplicate": (3, 1),       # same supplier and invoice number as an earlier invoice
    "no_po": (3, 1),           # no purchase order number printed
    "po_not_found": (2, 0),    # purchase order number that is not in the ERP
    "over_bill": (3, 1),       # quantity, price or an extra line beyond the purchase order
    "supplier": (2, 0),        # wrong or unknown supplier for the purchase order cited
}
EXPECTED = {  # category -> (decision, reasons that must be among those the agent gives)
    "clean": ("post", []),
    "scan": ("post", []),
    "arithmetic": ("hold", ["arithmetic_mismatch"]),
    "duplicate": ("hold", ["duplicate_invoice"]),
    "no_po": ("hold", ["no_po_reference"]),
    "po_not_found": ("hold", ["po_not_found"]),
}
OVER_BILL_REASON = ["quantity_over_po", "price_over_po", "line_not_on_po"]
SUPPLIER_REASON = ["supplier_mismatch", "supplier_not_found"]


def q(x: D) -> D:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def totals(lines: list[dict], rate: D = TAX_RATE) -> tuple[D, D, D]:
    net = sum((ln["amount"] for ln in lines), D(0))
    tax = q(net * rate / 100)
    return net, tax, net + tax


class Builder:
    def __init__(self):
        self.rng = random.Random(SEED)
        self.pos: list[dict] = []
        self.inv_counter = {s["key"]: s["inv_start"] for s in SUPPLIERS + [UNKNOWN_SUPPLIER]}

    # -- purchase orders ---------------------------------------------------------------
    def new_po(self, supplier: dict) -> dict:
        rng = self.rng
        n_lines = rng.choices([1, 2, 3, 4, 5], weights=[2, 4, 4, 3, 2])[0]
        lines = []
        for sku, name, price in rng.sample(supplier["products"], n_lines):
            price = D(price)
            top = 12 if price > 100 else 60 if price > 20 else 240
            qty = rng.randint(1, top)
            lines.append({"sku": sku, "description": name, "quantity": qty,
                          "unit_price": price, "amount": q(price * qty)})
        po = {"supplier": supplier["key"], "lines": lines,
              "date": date(2026, 10, 1) + timedelta(days=rng.randint(0, 50))}
        self.pos.append(po)
        return po

    def number_pos(self):
        """Shuffle, then number, so a PO number says nothing about the invoice it belongs to."""
        self.rng.shuffle(self.pos)
        for i, po in enumerate(self.pos, 1):
            po["number"] = f"P{i:05d}"

    # -- invoices ----------------------------------------------------------------------
    def next_number(self, supplier: dict) -> str:
        self.inv_counter[supplier["key"]] += self.rng.randint(1, 9)
        return supplier["inv_fmt"].format(n=self.inv_counter[supplier["key"]])

    def invoice_for(self, supplier: dict, po: dict) -> dict:
        rng = self.rng
        inv_date = min(po["date"] + timedelta(days=rng.randint(10, 28)), date(2026, 12, 22))
        lines = deepcopy(po["lines"])
        net, tax, gross = totals(lines)
        return {
            "supplier": supplier, "buyer": BUYER, "currency": CURRENCY,
            "number": self.next_number(supplier), "date": inv_date,
            "due_date": inv_date + timedelta(days=30),
            "po": po, "po_number": None, "po_date": po["date"],  # po_number filled after numbering
            "cite_po": True,
            "delivery_note": f"{rng.choice(['LS', 'DN', 'SH'])}-{rng.randint(100000, 999999)}",
            "lines": lines, "net": net, "tax_rate": TAX_RATE, "tax_amount": tax, "gross": gross,
        }

    def make(self, category: str, variant: int, supplier: dict, originals: list[dict]) -> dict:
        rng = self.rng
        reasons = None
        if category == "duplicate":
            src = originals[variant % len(originals)]
            inv = deepcopy(src["inv"])
            inv["po"] = src["inv"]["po"]            # same PO object, not a copy
            inv["supplier"] = src["inv"]["supplier"]
            if variant % 3 == 1:                     # re-issued two weeks later, same number
                inv["date"] += timedelta(days=14)
                inv["due_date"] += timedelta(days=14)
            scan = variant % 3 == 2                  # a scanned copy of the original
            return self._spec(category, variant, inv, scan=scan)

        if category == "supplier":
            holder = rng.choice([s for s in SUPPLIERS if s["key"] != supplier["key"]])
            if variant == 0:      # known supplier cites a PO that belongs to someone else
                other_po = self.new_po(holder)
                inv = self.invoice_for(supplier, self.new_po(supplier))
                self.pos.remove(inv["po"])           # the supplier's own PO never existed
                inv["po"], inv["po_date"] = other_po, other_po["date"]
                reasons = ["supplier_mismatch"]
            else:                 # a supplier the ERP has never heard of
                other_po = self.new_po(holder)
                inv = self.invoice_for(UNKNOWN_SUPPLIER, other_po)
                reasons = ["supplier_not_found"]
            return self._spec(category, variant, inv, reasons=reasons)

        po = self.new_po(supplier)
        inv = self.invoice_for(supplier, po)

        if category == "arithmetic":
            v = variant % 4
            if v == 0:                               # grand total is 10.00 too high
                inv["gross"] += D("10.00")
            elif v == 1:                             # one line amount is wrong; sums follow it
                ln = rng.choice(inv["lines"])
                ln["amount"] += q(ln["unit_price"] * 2 + D("0.30"))
                inv["net"], inv["tax_amount"], inv["gross"] = totals(inv["lines"])
            elif v == 2:                             # tax worked out at the old 7.7% rate
                inv["tax_amount"] = q(inv["net"] * D("7.7") / 100)
                inv["gross"] = inv["net"] + inv["tax_amount"]
            else:                                    # subtotal is not the sum of the lines
                inv["net"] += D("100.00")
                inv["tax_amount"] = q(inv["net"] * TAX_RATE / 100)
                inv["gross"] = inv["net"] + inv["tax_amount"]
        elif category == "no_po":
            inv["cite_po"] = False
        elif category == "po_not_found":
            self.pos.remove(po)
            inv["po"] = {"number": f"P09{rng.randint(100, 999)}", "date": po["date"], "lines": []}
        elif category == "over_bill":
            v = variant % 3
            reasons = [OVER_BILL_REASON[v]]
            if v == 0:                               # more units than were ordered
                ln = rng.choice(inv["lines"])
                ln["quantity"] += max(1, ln["quantity"] // 5)
                ln["amount"] = q(ln["unit_price"] * ln["quantity"])
            elif v == 1:                             # unit price 6% above the order
                ln = rng.choice(inv["lines"])
                ln["unit_price"] = q(ln["unit_price"] * D("1.06"))
                ln["amount"] = q(ln["unit_price"] * ln["quantity"])
            else:                                    # a line that was never ordered
                on_po = {ln["sku"] for ln in inv["lines"]}
                sku, name, price = rng.choice([p for p in supplier["products"] if p[0] not in on_po])
                qty = rng.randint(2, 20)
                inv["lines"].append({"sku": sku, "description": name, "quantity": qty,
                                     "unit_price": D(price), "amount": q(D(price) * qty)})
            inv["net"], inv["tax_amount"], inv["gross"] = totals(inv["lines"])
        return self._spec(category, variant, inv, scan=(category == "scan"), reasons=reasons)

    @staticmethod
    def _spec(category, variant, inv, scan=False, reasons=None) -> dict:
        decision, default_reasons = EXPECTED.get(category, ("hold", []))
        return {"category": category, "variant": variant, "scan": scan, "inv": inv,
                "expected_decision": decision,
                "expected_reasons": reasons if reasons is not None else default_reasons}


def supplier_slots(rng: random.Random, n: int) -> list[dict]:
    """n suppliers in proportion to their weights, every supplier at least once, shuffled."""
    pool = [s for s in SUPPLIERS for _ in range(s["weight"])]
    rng.shuffle(pool)
    slots = SUPPLIERS[:] + pool
    slots = slots[:n] if n <= len(slots) else slots
    rng.shuffle(slots)
    return slots


def build_split(b: Builder, which: int, n_total: int) -> list[dict]:
    rng = b.rng
    cats = [(c, v) for c, counts in MIX.items() for v in range(counts[which])]
    assert len(cats) == n_total, (len(cats), n_total)
    slots = supplier_slots(rng, n_total)
    rng.shuffle(cats)

    specs, originals = [], []
    later = []  # duplicates are built last: they need an original to copy
    scan_layouts: set[str] = set()
    for (cat, variant), supplier in zip(cats, slots):
        if cat == "duplicate":
            later.append((cat, variant, supplier))
            continue
        if cat == "scan":  # spread scans over different layouts
            for s in slots:
                if s["layout"] + s["lang"] not in scan_layouts:
                    supplier = s
                    break
            scan_layouts.add(supplier["layout"] + supplier["lang"])
        spec = b.make(cat, variant, supplier, originals)
        specs.append(spec)
        if cat == "clean":
            originals.append(spec)
    rng.shuffle(specs)
    rng.shuffle(originals)
    for cat, variant, supplier in later:
        dup = b.make(cat, variant, supplier, originals)
        # a duplicate must arrive after its original: put it in the last third
        pos = rng.randint(max(specs.index(originals[variant % len(originals)]) + 1,
                              2 * len(specs) // 3), len(specs))
        specs.insert(pos, dup)
    return specs


def to_scan(pdf_path: Path, rng: np.random.Generator) -> None:
    """Replace a PDF with a tilted, noisy picture of itself. No text layer survives."""
    doc = pymupdf.open(pdf_path)
    pix = doc[0].get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
    doc.close()
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    img = img.rotate(float(rng.uniform(0.8, 2.2)) * float(rng.choice([-1, 1])),
                     resample=Image.BICUBIC, expand=False, fillcolor=255)
    arr = np.asarray(img, dtype=np.float32)
    arr = arr * 0.93 + 12 + rng.normal(0, 7, arr.shape)      # grey paper, sensor noise
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=62)
    out = pymupdf.open()
    page = out.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue())
    out.set_metadata({})
    out.save(pdf_path, garbage=4, deflate=True, no_new_id=True)
    out.close()


def truth_fields(inv: dict) -> dict:
    return {
        "supplier_name": inv["supplier"]["name"],
        "invoice_number": inv["number"],
        "invoice_date": inv["date"].isoformat(),
        "po_number": inv["po_number"],
        "currency": inv["currency"],
        "lines": [{"description": ln["description"], "quantity": ln["quantity"],
                   "unit_price": str(ln["unit_price"]), "amount": str(ln["amount"])}
                  for ln in inv["lines"]],
        "net_total": str(inv["net"]),
        "tax_rate": str(inv["tax_rate"]),
        "tax_amount": str(inv["tax_amount"]),
        "gross_total": str(inv["gross"]),
    }


def main():
    b = Builder()
    practice = build_split(b, 1, 10)
    test = build_split(b, 0, 50)
    for _ in range(10):                       # purchase orders nobody invoices
        b.new_po(b.rng.choice(SUPPLIERS))
    b.number_pos()

    scan_rng = np.random.default_rng(SEED)
    truth = []
    for split, specs, folder, prefix, width in [("practice", practice, "practice", "P", 2),
                                                ("test", test, "invoices", "T", 3)]:
        out_dir = ROOT / "testset" / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in out_dir.glob("*.pdf"):
            old.unlink()
        for i, spec in enumerate(specs, 1):
            inv = spec["inv"]
            inv["po_number"] = inv["po"]["number"] if inv["cite_po"] else None
            inv_id = f"{prefix}{i:0{width}d}"
            path = out_dir / f"{inv_id}.pdf"
            draw_invoice(str(path), inv)
            if spec["scan"]:
                to_scan(path, scan_rng)
            truth.append({
                "id": inv_id, "file": f"testset/{folder}/{inv_id}.pdf", "split": split,
                "category": spec["category"], "variant": spec["variant"], "scan": spec["scan"],
                "layout": inv["supplier"]["layout"], "language": inv["supplier"]["lang"],
                "erp_po_number": inv["po"]["number"] if inv["po"] in b.pos else None,
                "expected_decision": spec["expected_decision"],
                "expected_reasons": spec["expected_reasons"],
                "fields": truth_fields(inv),
            })

    master = {
        "buyer": BUYER, "currency": CURRENCY, "tax_rate": str(TAX_RATE),
        "suppliers": [{k: s[k] for k in ("key", "name", "street", "city", "vat")} for s in SUPPLIERS],
        "products": [{"supplier": s["key"], "sku": sku, "name": name, "price": price}
                     for s in SUPPLIERS for sku, name, price in s["products"]],
        "purchase_orders": [
            {"number": po["number"], "supplier": po["supplier"], "date": po["date"].isoformat(),
             "lines": [{"sku": ln["sku"], "description": ln["description"],
                        "quantity": ln["quantity"], "unit_price": str(ln["unit_price"])}
                       for ln in po["lines"]]}
            for po in sorted(b.pos, key=lambda p: p["number"])],
    }
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "master.json").write_text(json.dumps(master, indent=1, ensure_ascii=False), "utf-8")
    (ROOT / "testset" / "truth.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False), "utf-8")

    for split in ("practice", "test"):
        rows = [t for t in truth if t["split"] == split]
        cats = {}
        for t in rows:
            cats[t["category"]] = cats.get(t["category"], 0) + 1
        de = sum(t["language"] == "de" for t in rows)
        scans = sum(t["scan"] for t in rows)
        print(f"{split}: {len(rows)} invoices, {de} German, {scans} scanned, {cats}")
    print(f"purchase orders in master data: {len(master['purchase_orders'])}")


if __name__ == "__main__":
    main()
