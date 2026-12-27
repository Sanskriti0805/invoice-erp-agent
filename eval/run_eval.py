"""Run the agent over a split of the test set and write down what happened.

    python -m eval.run_eval --split test --label first-run

Needs a freshly seeded Odoo (python -m erp.reset), because duplicates and "already billed"
depend on what earlier invoices left behind. Writes results/<label>/ with one record per
invoice, a summary.json and a summary.md. Nothing here changes the agent; it only measures it.
"""
import argparse
import json
import os
import subprocess
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from agent.normalise import normalise
from agent.run import build, process

from .power import GpuPower
from .score import ALL_FIELDS, accuracy_table, score_fields

ROOT = Path(__file__).resolve().parent.parent


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "agent", "eval", "erp", "testset"],
                               cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return out.stdout.strip() + ("+uncommitted" if dirty else "")
    except OSError:
        return "unknown"


def summarise(rows: list[dict], meta: dict) -> dict:
    n = len(rows)
    should_post = [r for r in rows if r["expected_decision"] == "post"]
    should_hold = [r for r in rows if r["expected_decision"] == "hold"]
    posted = [r for r in rows if r["decision"] == "post"]
    held = [r for r in rows if r["decision"] == "hold"]
    return {
        **meta,
        "invoices": n,
        "field_accuracy": {f: {"correct": c, "total": t} for f, c, t in accuracy_table([r["scores"] for r in rows])},
        "invoices_read_fully_correct": sum(all(r["scores"].values()) for r in rows),
        "decisions": {
            "posted": len(posted), "held": len(held),
            "clean_and_posted": sum(r["decision"] == "post" for r in should_post),
            "clean_but_held": sum(r["decision"] == "hold" for r in should_post),
            "broken_and_held": sum(r["decision"] == "hold" for r in should_hold),
            "broken_but_posted": sum(r["decision"] == "post" for r in should_hold),
            "held_for_the_expected_reason": sum(r["decision"] == "hold" and r["expected_reason_given"] for r in should_hold),
            "posted_with_a_misread_field": sum(not all(r["scores"].values()) for r in posted),
        },
        "share_sent_to_human": round(len(held) / n, 3),
        "seconds_per_invoice": {
            "total_mean": round(sum(r["total_seconds"] for r in rows) / n, 2),
            "model_mean": round(sum(r["model_seconds"] for r in rows) / n, 2),
            "erp_mean": round(sum(r["erp_seconds"] for r in rows) / n, 2),
            "total_max": max(r["total_seconds"] for r in rows),
            "text_invoice_mean": _mean([r["total_seconds"] for r in rows if r["mode"] == "text"]),
            "scan_mean": _mean([r["total_seconds"] for r in rows if r["mode"] == "image"]),
        },
        "tokens_per_invoice": {
            "prompt_mean": round(sum(r["prompt_tokens"] for r in rows) / n),
            "output_mean": round(sum(r["output_tokens"] for r in rows) / n),
        },
        "list_price_usd": {
            "per_invoice": _round(sum(r["cost_usd"] or 0 for r in rows) / n, 6),
            "total": _round(sum(r["cost_usd"] or 0 for r in rows), 5),
        } if any(r.get("cost_usd") for r in rows) else None,
        "gpu_energy": {
            "watt_hours_total": _round(sum(r["gpu_wh"] or 0 for r in rows), 3),
            "watt_hours_per_invoice": _round(sum(r["gpu_wh"] or 0 for r in rows) / n, 4),
            "note": "GPU board power from nvidia-smi during each invoice; excludes CPU, screen and Odoo",
        },
    }


def _mean(xs):
    return round(sum(xs) / len(xs), 2) if xs else None


def _round(x, k):
    return round(x, k) if x is not None else None


def to_markdown(s: dict, rows: list[dict]) -> str:
    d, t = s["decisions"], s["seconds_per_invoice"]
    out = [f"# Run `{s['label']}`", "",
           f"{s['started']} · commit `{s['commit']}` · split `{s['split']}` · "
           f"text model `{s['text_model']}` · scan model `{s['vision_model']}` · OCR check `{s['ocr_model']}`", "",
           "## Decisions", "",
           "| | Count |", "|---|---|",
           f"| Invoices | {s['invoices']} |",
           f"| Clean and posted | {d['clean_and_posted']} |",
           f"| Clean but held (a person has to look for nothing) | {d['clean_but_held']} |",
           f"| Broken and held | {d['broken_and_held']} |",
           f"| **Broken but posted** | **{d['broken_but_posted']}** |",
           f"| Held for the expected reason | {d['held_for_the_expected_reason']} of {d['broken_and_held'] + d['broken_but_posted']} |",
           f"| Posted with a misread field | {d['posted_with_a_misread_field']} |",
           f"| Share sent to a human | {s['share_sent_to_human']:.0%} |", "",
           "## Reading accuracy per field", "", "| Field | Correct |", "|---|---|"]
    for f, v in s["field_accuracy"].items():
        out.append(f"| {f} | {v['correct']} / {v['total']} |")
    out += ["", f"Invoices with every field read correctly: {s['invoices_read_fully_correct']} / {s['invoices']}", "",
            "## Cost per invoice", "",
            f"- {t['total_mean']} s on average ({t['model_mean']} s model, {t['erp_mean']} s Odoo), slowest {t['total_max']} s",
            f"- text PDFs {t['text_invoice_mean']} s, scans {t['scan_mean']} s",
            f"- {s['tokens_per_invoice']['prompt_mean']} prompt tokens and {s['tokens_per_invoice']['output_mean']} output tokens on average",
            *([f"- ${s['list_price_usd']['per_invoice']:.5f} per invoice at the provider's list price"] if s.get("list_price_usd") else []),
            f"- {s['gpu_energy']['watt_hours_per_invoice']} Wh of GPU energy per invoice ({s['gpu_energy']['note']})", "",
            "## Every invoice", "",
            "| Id | Kind | Expected | Did | Seconds | Misread | Reasons |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        mark = "" if r["decision"] == r["expected_decision"] else " ⚠"
        reasons = "; ".join(sorted({x.split(":")[0] for x in r["reasons"]}))
        kind = r["category"] + (" (scan)" if r["scan"] else "")
        out.append(f"| {r['id']} | {kind} | {r['expected_decision']} | {r['decision']}{mark} | "
                   f"{r['total_seconds']} | {', '.join(r['wrong_fields'])} | {reasons} |")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["practice", "test"], required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--only", nargs="*", help="invoice ids, for debugging on the practice set")
    args = ap.parse_args()

    truth = [t for t in json.loads((ROOT / "testset" / "truth.json").read_text("utf-8"))
             if t["split"] == args.split and (not args.only or t["id"] in args.only)]
    erp, text_model, vision_model, ocr_model, policy, reviewer = build()
    out_dir = ROOT / "results" / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"label": args.label, "split": args.split, "started": datetime.now().isoformat(timespec="seconds"),
            "commit": git_commit(), "text_model": text_model.name, "vision_model": vision_model.name,
            "ocr_model": ocr_model.name if ocr_model else None,
            "policy": {k: str(v) for k, v in asdict(policy).items()}}

    rows = []
    with GpuPower() as power:
        time.sleep(3)
        idle = power.mean_watts(0, time.perf_counter())
        for t in truth:
            t0 = time.perf_counter()
            res = process(ROOT / t["file"], erp, text_model, vision_model, ocr_model, policy, reviewer)
            t1 = time.perf_counter()
            inv = normalise(res.raw) if res.raw else None
            scores = score_fields(inv, t["fields"])
            codes = {r.split(":")[0] for r in res.reasons}
            row = {"id": t["id"], "category": t["category"], "variant": t["variant"], "scan": t["scan"],
                   "layout": t["layout"], "language": t["language"],
                   "expected_decision": t["expected_decision"], "expected_reasons": t["expected_reasons"],
                   **asdict(res),
                   "expected_reason_given": set(t["expected_reasons"]) <= codes,
                   "scores": scores, "wrong_fields": [f for f in ALL_FIELDS if not scores[f]],
                   "gpu_wh": power.watt_hours(t0, t1)}
            row["file"] = t["file"]
            rows.append(row)
            flag = "" if res.decision == t["expected_decision"] else "   <-- not what was expected"
            print(f"{t['id']} {t['category']:13} {res.decision:5} {res.total_seconds:6.1f}s "
                  f"{sorted(codes) or ''}{flag}", flush=True)
            (out_dir / "results.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")
    meta["gpu_idle_watts_before_run"] = _round(idle, 1)
    summary = summarise(rows, meta)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), "utf-8")
    (out_dir / "summary.md").write_text(to_markdown(summary, rows), "utf-8")
    print(f"\nwrote {out_dir / 'summary.md'}")
    print(json.dumps(summary["decisions"], indent=1))


if __name__ == "__main__":
    main()
