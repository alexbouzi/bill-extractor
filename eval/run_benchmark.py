"""Run every sample bill through each model once and write results/<model>_<edge>px.json.

Usage:
  python -m eval.run_benchmark --models claude-haiku-5-5 claude-sonnet-5-5 --max-edge 1568
Each run makes live API calls (costs money): one per bill per model per edge.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from app import pipeline
from app.providers import ExtractionError
from app.validate import digits, norm

ROOT = Path(__file__).resolve().parent.parent
TRUTH = json.loads((ROOT / "eval" / "ground_truth.json").read_text(encoding="utf-8"))
FIELDS = ("full_name", "street", "postal_code", "city", "supply_number")


def score(form: dict, truth: dict) -> dict:
    out = {}
    for f in FIELDS:
        key = digits if f == "supply_number" else norm
        out[f] = any(key(form.get(f, "")) == key(t) for t in truth[f])
    return out


def bench(model: str, max_edge: int) -> dict:
    bills = []
    for name, truth in TRUTH.items():
        if name.startswith("_"):
            continue
        data = (ROOT / "samples" / name).read_bytes()
        try:
            r = pipeline.run(data, model, max_edge)
        except ExtractionError as e:
            bills.append({"file": name, "error": str(e)})
            continue
        s = score(r["form"], truth)
        m = r["meta"]
        bills.append({
            "file": name,
            "provider": truth["provider"],
            "form": r["form"],
            "warnings": r["warnings"],
            "correct": s,
            "correct_count": f"{sum(s.values())}/{len(FIELDS)}",
            "response_time_ms": m["latency_ms"],
            "input_tokens": m["input_tokens"],
            "output_tokens": m["output_tokens"],
            "api_calls": m["calls"],
            "cost": m["cost"],
            "extracted_raw": r["extracted"],
        })
        print(f"{model} {max_edge}px {name}: {bills[-1]['correct_count']} "
              f"{m['latency_ms']}ms in={m['input_tokens']} out={m['output_tokens']}")
    ok = [b for b in bills if "error" not in b]
    return {
        "model": model,
        "max_edge_px": max_edge,
        "prompt_version": pipeline.PROMPT_VERSION,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bills": bills,
        "totals": {
            "fields_correct": f"{sum(sum(b['correct'].values()) for b in ok)}/{len(FIELDS) * len(bills)}",
            "input_tokens": sum(b["input_tokens"] for b in ok),
            "output_tokens": sum(b["output_tokens"] for b in ok),
            "usd": round(sum((b["cost"] or {}).get("usd") or 0 for b in ok), 8),
            "eur": round(sum((b["cost"] or {}).get("eur") or 0 for b in ok), 8),
        },
    }


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--max-edge", nargs="+", type=int, default=[1568])
    args = ap.parse_args()
    (ROOT / "results").mkdir(exist_ok=True)
    for model in args.models:
        for edge in args.max_edge:
            res = bench(model, edge)
            path = ROOT / "results" / f"{model}_{edge}px.json"
            path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"-> {path.relative_to(ROOT)}  {res['totals']}")


if __name__ == "__main__":
    main()
