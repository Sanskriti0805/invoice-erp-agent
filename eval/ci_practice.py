"""Ten practice invoices, read live by the hosted model, on every change. Fails the build below the line.

    python -m eval.ci_practice

There is no GPU on a GitHub runner, so the OCR second reader (a local model) is not available: a scan
is read twice by the hosted model instead. The ERP is the in-memory one. The measured set is not used.
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

from agent.checks import Policy
from agent.models import GeminiModel
from agent.normalise import normalise
from agent.run import load_env, process
from tests.fakes import ROOT, TRUTH, FakeDb, FakeOdoo

from .score import ALL_FIELDS, score_fields

MIN_FIELDS, MIN_DECISIONS = 0.95, 9          # of the 140 fields; of the 10 decisions
MODEL = "gemini-3.5-flash-lite"


def main():
    load_env()
    erp, model, rows = FakeOdoo(FakeDb()), GeminiModel(MODEL), []
    for t in (t for t in TRUTH if t["split"] == "practice"):
        res = process(ROOT / t["file"], erp, model, model, None, Policy(), 2, today=date(2026, 12, 25))
        if any(r.startswith("model_error") for r in res.reasons):
            sys.exit(f"{t['id']}: the model could not be asked, so this run says nothing: {res.reasons[0][:300]}")
        s = score_fields(normalise(res.raw), t["fields"])
        rows.append({"id": t["id"], "kind": t["category"], "want": t["expected_decision"], "got": res.decision,
                     "wrong": [f for f in ALL_FIELDS if not s[f]], "cost_usd": res.cost_usd, "seconds": res.model_seconds})
    right = sum(len(ALL_FIELDS) - len(r["wrong"]) for r in rows)
    decided = sum(r["got"] == r["want"] for r in rows)
    bad = [r["id"] for r in rows if r["want"] == "hold" and r["got"] == "post"]
    total = len(rows) * len(ALL_FIELDS)
    ok = right / total >= MIN_FIELDS and decided >= MIN_DECISIONS and not bad
    text = "\n".join([f"### Practice invoices read live by `{MODEL}`: {'passed' if ok else 'FAILED'}", "",
                      f"- fields read correctly: {right} of {total} (needs {MIN_FIELDS:.0%})",
                      f"- decisions as expected: {decided} of {len(rows)} (needs {MIN_DECISIONS})",
                      f"- broken invoices posted: {len(bad)} (needs 0)",
                      f"- list price: ${sum(r['cost_usd'] or 0 for r in rows):.4f} for the ten", "",
                      "| Invoice | Kind | Expected | Did | Misread |", "|---|---|---|---|---|",
                      *(f"| {r['id']} | {r['kind']} | {r['want']} | {r['got']} | {', '.join(r['wrong'])} |" for r in rows)])
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(text + "\n", "utf-8")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
