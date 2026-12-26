"""The same measured run as eval/run_eval.py, but through the running service.

    python -m eval.run_service_eval --split test --label cluster-run-1 --url http://127.0.0.1:8080

Hands every invoice of the split to the service in order, waits until each one is final, then
scores them against testset/truth.json exactly as run_eval does. Use it to show that packaging
the agent as a service in a cluster did not change what it decides.
"""
import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import requests

from agent.normalise import normalise

from .power import GpuPower
from .run_eval import git_commit, summarise, to_markdown
from .score import ALL_FIELDS, score_fields

ROOT = Path(__file__).resolve().parent.parent
FINAL = ("posted", "held", "failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["practice", "test"], required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--note", default="through the service")
    args = ap.parse_args()

    truth = [t for t in json.loads((ROOT / "testset" / "truth.json").read_text("utf-8")) if t["split"] == args.split]
    health = requests.get(f"{args.url}/health", timeout=20)
    if health.status_code != 200:
        raise SystemExit(f"the service is not healthy, not starting: {health.text[:400]}")
    out_dir = ROOT / "results" / args.label
    out_dir.mkdir(parents=True, exist_ok=True)

    with GpuPower() as power:
        t_start = time.perf_counter()
        ids = {}
        for t in truth:                                 # one worker, first in first out: order is kept
            r = requests.put(f"{args.url}/invoices/{t['id']}.pdf", data=(ROOT / t["file"]).read_bytes(), timeout=30)
            r.raise_for_status()
            ids[t["id"]] = r.json()["id"]
            time.sleep(0.05)
        done: dict[str, dict] = {}
        while len(done) < len(truth):
            for tid, item_id in ids.items():
                if tid in done:
                    continue
                item = requests.get(f"{args.url}/invoices/{item_id}", params={"full": "true"}, timeout=30).json()
                if item["status"] in FINAL:
                    done[tid] = item
                    flag = "" if item["decision"] == next(t for t in truth if t["id"] == tid)["expected_decision"] \
                        else "   <-- not what was expected"
                    print(f"{tid} {item['status']:7} attempts {item['attempts']} "
                          f"{sorted({r.split(':')[0] for r in item['reasons']}) or ''}{flag}", flush=True)
            time.sleep(2)
        t_end = time.perf_counter()
        wh_total = power.watt_hours(t_start, t_end)

    rows = []
    for t in truth:
        item = done[t["id"]]
        res = item["result"]
        inv = normalise(res["raw"]) if res.get("raw") else None
        scores = score_fields(inv, t["fields"])
        codes = {r.split(":")[0] for r in res["reasons"]}
        rows.append({"id": t["id"], "category": t["category"], "variant": t["variant"], "scan": t["scan"],
                     "layout": t["layout"], "language": t["language"],
                     "expected_decision": t["expected_decision"], "expected_reasons": t["expected_reasons"],
                     **res, "file": t["file"], "queue_status": item["status"], "attempts": item["attempts"],
                     "expected_reason_given": set(t["expected_reasons"]) <= codes,
                     "scores": scores, "wrong_fields": [f for f in ALL_FIELDS if not scores[f]],
                     "gpu_wh": (wh_total / len(truth)) if wh_total else None})
    meta = {"label": args.label, "split": args.split, "started": datetime.now().isoformat(timespec="seconds"),
            "commit": git_commit(), "note": args.note, "wall_clock_seconds": round(t_end - t_start, 1),
            "text_model": "see service config", "vision_model": "see service config", "ocr_model": "see service config",
            "retried_invoices": sum(r["attempts"] > 1 for r in rows)}
    summary = summarise(rows, meta)
    (out_dir / "results.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), "utf-8")
    (out_dir / "summary.md").write_text(to_markdown(summary, rows), "utf-8")
    print(f"\nwrote {out_dir / 'summary.md'}  ({meta['wall_clock_seconds']} s wall clock)")
    print(json.dumps(summary["decisions"], indent=1))


if __name__ == "__main__":
    main()
