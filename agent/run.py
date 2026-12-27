"""One invoice, start to finish.

    python -m agent.run path/to/invoice.pdf

read  ->  look up supplier, purchase order, earlier bills  ->  check  ->  write to Odoo

What ends up in Odoo:
  no reasons to hold        a vendor bill linked to the purchase order, posted
  any reason to hold        a draft vendor bill with the PDF, a note listing the reasons,
                            and a to-do for the reviewer
  duplicate invoice number  no new bill. The PDF and a note go on the bill that already exists.
"""
import html
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from .checks import ErpFacts, Policy, Reason, match_lines, match_supplier, run_checks
from .erp import Odoo, OdooError, marker_text
from .extract import Extraction, extract
from .models import OllamaModel, make_model
from .normalise import Invoice, normalise


@dataclass
class Result:
    file: str
    decision: str                       # "post" or "hold"
    reasons: list[str]
    bill_id: int | None = None
    bill_name: str | None = None
    bill_state: str | None = None
    mode: str | None = None             # "text" or "image"
    raw: dict | None = None             # what the model returned
    model_seconds: float = 0.0
    erp_seconds: float = 0.0
    total_seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None       # list price of a hosted model; None for a local one
    erp_calls: int = 0
    errors: list[str] = field(default_factory=list)
    retryable: bool = False             # service mode: nothing final happened, try again later
    reading_problems: list[str] = field(default_factory=list)   # why the reading itself is doubtful
    resumed: bool = False               # service mode: picked up a bill started before a crash


def load_env(path: Path = Path(__file__).resolve().parent.parent / ".env") -> None:
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())


def reasons_html(reasons: list[Reason], inv: Invoice | None, mode: str) -> str:
    items = "".join(f"<li><b>{html.escape(r.code)}</b>: {html.escape(r.detail)}</li>" for r in reasons)
    read = ""
    if inv is not None:
        read = (f"<p>Read from the {'scan' if mode == 'image' else 'PDF'}: invoice "
                f"{html.escape(str(inv.invoice_number))}, dated {inv.invoice_date}, "
                f"order {html.escape(str(inv.po_number))}, total {inv.gross_total} {inv.currency}.</p>")
    return f"<p>Held by the invoice agent. Not posted because:</p><ul>{items}</ul>{read}"


def process(pdf: str | Path, erp: Odoo, text_model: OllamaModel, vision_model: OllamaModel,
            ocr_model: OllamaModel | None, policy: Policy, reviewer_id: int,
            today: date | None = None, marker: str | None = None, service_mode: bool = False) -> Result:
    """One invoice, start to finish.

    `marker` and `service_mode` are for the always-on service (service/). With a marker, a bill
    started before a crash is found and finished instead of duplicated. In service mode, a model
    or ERP outage returns `retryable=True` and writes nothing final, so the queue can try again.
    """
    t_start = time.perf_counter()
    today = today or date.today()
    erp_calls0, erp_seconds0 = erp.calls, erp.seconds
    res = Result(file=str(pdf), decision="hold", reasons=[])

    # 1. read
    ex: Extraction = extract(pdf, text_model, vision_model, ocr_model)
    res.mode, res.raw, res.reading_problems = ex.mode, ex.raw, list(ex.problems)
    if ex.usage:
        res.model_seconds = ex.usage.seconds
        res.prompt_tokens, res.output_tokens = ex.usage.prompt_tokens, ex.usage.output_tokens
        res.cost_usd = ex.usage.cost_usd
    inv = normalise(ex.raw) if ex.raw else None

    reasons: list[Reason] = []
    supplier = po = matched = None
    same_number: list[dict] = []
    if inv is None and service_mode:
        # The model could not be reached or returned nothing usable. Do not write to the ERP;
        # the queue retries, and gives up into a draft bill only after its last attempt.
        res.retryable = True
        res.reasons = ex.problems or ["model_error:no reading"]
        res.errors = list(res.reasons)
        res.total_seconds = round(time.perf_counter() - t_start, 3)
        return res
    started = None                      # a bill this agent began for this item before a crash
    try:
        if marker:
            started = erp.bill_by_marker(marker)
            if started and started["state"] == "posted":
                res.decision, res.resumed = "post", True
                res.bill_id, res.bill_name, res.bill_state = started["id"], started["name"] or None, "posted"
                res.total_seconds = round(time.perf_counter() - t_start, 3)
                return res
        if inv is None:
            reasons = [Reason(*p.partition(":")[::2]) for p in ex.problems] or [Reason("model_error", "no reading")]
        else:
            # 2. look up
            supplier = match_supplier(inv.supplier_name, erp.suppliers(), policy.supplier_match_threshold)
            po = erp.purchase_order(inv.po_number) if inv.po_number else None
            if supplier and inv.invoice_number:
                same_number = erp.bills_with_number(supplier.id, inv.invoice_number)
            if started:                 # our own unfinished draft is not a duplicate of itself
                same_number = [b for b in same_number if b["id"] != started["id"]]
                if po:
                    po.bill_ids = [i for i in po.bill_ids if i != started["id"]]
            matched = match_lines(inv, po, policy.line_match_threshold) if po else None
            # 3. check
            reasons = run_checks(inv, ex.problems, ErpFacts(supplier, po, same_number), policy, today, matched)

        # 4. write
        if same_number:
            # Never create a second bill for an invoice number the ERP already has.
            original = same_number[0]
            res.bill_id, res.bill_name, res.bill_state = original["id"], original["name"] or None, original["state"]
            tag = f" [{marker_text(marker)}]" if marker else ""
            if not (marker and erp.has_note(original["id"], marker_text(marker))):   # not already done
                erp.attach_pdf(original["id"], pdf)
                erp.note(original["id"], "<p>The invoice agent received this invoice number again "
                                         f"({html.escape(Path(pdf).name)}). No second bill was created.{tag}</p>"
                                         + reasons_html(reasons, inv, ex.mode))
                erp.todo(original["id"], "Duplicate invoice received: check nothing is paid twice", reviewer_id)
        else:
            empty = Invoice(None, None, None, None, None, [], None, None, None, None)
            if started:
                bill_id, res.resumed = started["id"], True
            else:
                bill_id = erp.create_draft_bill(inv or empty, supplier, po, matched, marker)
            res.bill_id = bill_id
            if not (started and erp.has_attachment(bill_id, Path(pdf).name)):
                erp.attach_pdf(bill_id, pdf)
            bill = erp.bill(bill_id)
            if inv is not None and inv.gross_total is not None:
                if abs(D(str(bill["amount_total"])) - inv.gross_total) > policy.amount_tolerance:
                    reasons.append(Reason("erp_total_mismatch",
                                          f"Odoo computes {bill['amount_total']}, invoice says {inv.gross_total}"))
            if reasons:
                if not (started and started["activity_ids"]):       # the to-do is the last write
                    erp.note(bill_id, reasons_html(reasons, inv, ex.mode))
                    erp.todo(bill_id, f"Review held invoice: {reasons[0].code}", reviewer_id)
            else:
                erp.post_bill(bill_id)          # last step, on purpose
                res.decision = "post"
            bill = erp.bill(bill_id)
            res.bill_name, res.bill_state = bill["name"] or None, bill["state"]
    except OdooError as e:
        # The ERP refused or was unreachable. Nothing is posted; the invoice stays with a human.
        reasons = reasons + [Reason("erp_error", str(e))]
        res.errors.append(str(e))
        res.decision = "hold"
        res.retryable = service_mode and e.transient
        if res.bill_id:
            try:
                st = erp.bill(res.bill_id)
                res.bill_name, res.bill_state = st["name"] or None, st["state"]
            except OdooError:
                pass

    res.reasons = [str(r) for r in reasons]
    res.erp_calls = erp.calls - erp_calls0
    res.erp_seconds = round(erp.seconds - erp_seconds0, 3)
    res.model_seconds = round(res.model_seconds, 3)
    res.total_seconds = round(time.perf_counter() - t_start, 3)
    return res


def build(policy: Policy | None = None):
    load_env()
    erp = Odoo()
    text_model = make_model(os.environ.get("TEXT_MODEL", "bonsai-2:9b"))
    vision_model = make_model(os.environ.get("VISION_MODEL", "bonsai-2:9b"))
    ocr_name = os.environ.get("OCR_MODEL", "glm-ocr")
    ocr_model = OllamaModel(ocr_name) if ocr_name else None     # the OCR second reader is a local model
    reviewer = erp.reviewer_id(os.environ.get("REVIEWER_LOGIN", "admin"))
    return erp, text_model, vision_model, ocr_model, policy or Policy(), reviewer


if __name__ == "__main__":
    erp, tm, vm, om, policy, reviewer = build()
    for path in sys.argv[1:]:
        print(json.dumps(asdict(process(path, erp, tm, vm, om, policy, reviewer)), indent=1, ensure_ascii=False))
