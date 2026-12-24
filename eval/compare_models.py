"""Try candidate models on the ten practice invoices. Reading only, no ERP.

    python -m eval.compare_models --text MODEL_A --vision MODEL_B [--text MODEL_C ...]

Prints accuracy per field and seconds per invoice for each model, and writes the raw
readings to results/model-comparison/. The measured set is never touched here.
"""
import argparse
import json
import os
import re
from pathlib import Path

from agent.extract import extract
from agent.models import OllamaModel
from agent.normalise import normalise

from .score import ALL_FIELDS, score_fields

ROOT = Path(__file__).resolve().parent.parent
OCR_MODEL = os.environ.get("OCR_MODEL", "glm-ocr")   # set to "" to compare without the OCR check


def run(text_name: str, vision_name: str, truth: list[dict], out_dir: Path) -> dict:
    text_model, vision_model = OllamaModel(text_name), OllamaModel(vision_name)
    ocr_model = OllamaModel(OCR_MODEL) if OCR_MODEL else None
    rows = []
    for t in truth:
        ex = extract(ROOT / t["file"], text_model, vision_model, ocr_model)
        inv = normalise(ex.raw) if ex.raw else None
        scores = score_fields(inv, t["fields"])
        rows.append({
            "id": t["id"], "mode": ex.mode, "category": t["category"],
            "seconds": round(ex.usage.seconds, 2) if ex.usage else None,
            "prompt_tokens": ex.usage.prompt_tokens if ex.usage else None,
            "output_tokens": ex.usage.output_tokens if ex.usage else None,
            "problems": ex.problems, "unreadable": inv.unreadable if inv else None,
            "wrong_fields": [f for f, ok in scores.items() if not ok],
            "scores": scores, "raw": ex.raw,
        })
        wrong = ", ".join(rows[-1]["wrong_fields"]) or "all correct"
        print(f"  {t['id']} {ex.mode:5} {rows[-1]['seconds'] or 0:6.1f}s  {wrong}"
              + (f"  | flagged: {ex.problems}" if ex.problems else ""))
    tag = re.sub(r"[^A-Za-z0-9.]+", "_", f"{text_name}__{vision_name}")
    (out_dir / f"{tag}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), "utf-8")
    return {"text": text_name, "vision": vision_name, "rows": rows}


def summarise(result: dict) -> None:
    for mode in ("text", "image"):
        rows = [r for r in result["rows"] if r["mode"] == mode]
        if not rows:
            continue
        model = result["text"] if mode == "text" else result["vision"]
        n = len(rows)
        cells = sum(sum(r["scores"].values()) for r in rows)
        perfect = sum(not r["wrong_fields"] for r in rows)
        secs = [r["seconds"] for r in rows if r["seconds"]]
        print(f"\n{model} on {mode} invoices ({n}): {cells}/{n * len(ALL_FIELDS)} fields correct, "
              f"{perfect}/{n} invoices fully correct, "
              f"{sum(secs) / len(secs):.1f}s per invoice" if secs else "no timings")
        misses = {f: sum(not r["scores"][f] for r in rows) for f in ALL_FIELDS}
        print("  misses by field:", {f: m for f, m in misses.items() if m} or "none")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", action="append", required=True)
    ap.add_argument("--vision", action="append", required=True)
    args = ap.parse_args()
    truth = [t for t in json.loads((ROOT / "testset" / "truth.json").read_text("utf-8"))
             if t["split"] == "practice"]
    out_dir = ROOT / "results" / "model-comparison"
    out_dir.mkdir(parents=True, exist_ok=True)
    pairs = list(zip(args.text, args.vision)) if len(args.text) == len(args.vision) else \
        [(t, v) for t in args.text for v in args.vision]
    results = []
    for text_name, vision_name in pairs:
        print(f"\n=== text: {text_name} | vision: {vision_name} ===")
        results.append(run(text_name, vision_name, truth, out_dir))
    for res in results:
        summarise(res)


if __name__ == "__main__":
    main()
