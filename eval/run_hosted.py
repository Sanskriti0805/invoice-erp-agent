"""The 50 measured invoices, read by a hosted model.   python -m eval.run_hosted --label gemini-run-1

Reading is done several at a time; deciding is done one by one in arrival order, because duplicates
depend on what came before. Decisions use the in-memory ERP (tests/fakes.py), which gives the same
decisions as the real Odoo on the local model's readings (tests/test_replay.py). Scans are read twice
by the hosted model and the two readings must agree; the local run used a separate OCR model instead.
"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime

import agent.run as runner
from agent.checks import Policy
from agent.extract import extract
from agent.models import GeminiModel
from agent.normalise import normalise
from tests.fakes import ROOT, TRUTH, FakeDb, FakeOdoo

from .run_eval import git_commit, summarise, to_markdown
from .score import ALL_FIELDS, score_fields


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    runner.load_env()
    out = ROOT / "results" / "project-3" / args.label
    out.mkdir(parents=True, exist_ok=True)
    truth = [t for t in TRUTH if t["split"] == "test"]
    model, t0 = GeminiModel(args.model), time.time()

    def read(t):
        ex = extract(ROOT / t["file"], model, model, None)
        print(t["id"], "ok" if ex.raw else ex.problems, flush=True)
        return str(ROOT / t["file"]), ex

    with ThreadPoolExecutor(args.workers) as pool:
        read_by_file = dict(pool.map(read, truth))
    unread = [t["id"] for t in truth if read_by_file[str(ROOT / t["file"])].raw is None]
    if unread:                              # a quota problem is not a result about the model
        raise SystemExit(f"not a complete run, nothing saved: {len(unread)} could not be asked: {unread}")

    runner.extract = lambda pdf, *_: read_by_file[str(pdf)]
    erp, rows = FakeOdoo(FakeDb()), []
    for t in truth:
        res = runner.process(ROOT / t["file"], erp, model, model, None, Policy(), 2, today=date(2026, 12, 25))
        res.total_seconds = round(res.model_seconds, 3)
        s, codes = score_fields(normalise(res.raw), t["fields"]), {r.split(":")[0] for r in res.reasons}
        rows.append({"id": t["id"], "category": t["category"], "scan": t["scan"], "layout": t["layout"], "language": t["language"],
                     "expected_decision": t["expected_decision"], "expected_reasons": t["expected_reasons"],
                     **asdict(res), "file": t["file"], "expected_reason_given": set(t["expected_reasons"]) <= codes,
                     "scores": s, "wrong_fields": [f for f in ALL_FIELDS if not s[f]], "gpu_wh": None})
    meta = {"label": args.label, "split": "test", "started": datetime.now().isoformat(timespec="seconds"), "commit": git_commit(),
            "text_model": args.model, "vision_model": args.model, "ocr_model": "none: scans read twice by the same model",
            "erp": "in-memory", "wall_clock_seconds": round(time.time() - t0, 1)}
    summary = summarise(rows, meta)
    summary["gpu_energy"] = {"watt_hours_per_invoice": None, "note": "not known: it runs on Google's machines"}
    (out / "results.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), "utf-8")
    (out / "summary.md").write_text(to_markdown(summary, rows), "utf-8")
    print(json.dumps({"decisions": summary["decisions"], "fields": sum(v["correct"] for v in summary["field_accuracy"].values()),
                      "seconds": summary["seconds_per_invoice"], "tokens": summary["tokens_per_invoice"],
                      "price": summary["list_price_usd"], "wall": meta["wall_clock_seconds"]}, indent=1))
    for r in rows:
        if r["wrong_fields"] or r["decision"] != r["expected_decision"]:
            print(r["id"], r["category"], "scan" if r["scan"] else "", r["decision"], r["wrong_fields"], [x[:140] for x in r["reasons"]])


if __name__ == "__main__":
    main()
