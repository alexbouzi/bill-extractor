"""Run every sample bill through each model once and write results/<model>_<edge>px.json.

Usage:
  python -m eval.run_benchmark --models claude-haiku-5-5 claude-sonnet-5-5 --max-edge 1568
Each run makes live API calls (costs money): one per bill per model per edge.
"""
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from app import pipeline
from app.providers import ExtractionError
from app.schema import BillFields
from app.validate import build_form, digits, norm

ROOT = Path(__file__).resolve().parent.parent
TRUTH = json.loads((ROOT / "eval" / "ground_truth.json").read_text(encoding="utf-8"))
FIELDS = ("full_name", "street", "postal_code", "city", "supply_number")


def score(form: dict, truth: dict) -> dict:
    out = {}
    for f in FIELDS:
        key = digits if f == "supply_number" else norm
        out[f] = any(key(form.get(f, "")) == key(t) for t in truth[f])
    return out


def bench(model: str, max_edge: int, pause: float = 0) -> dict:
    bills = []
    for name, truth in TRUTH.items():
        if name.startswith("_"):
            continue
        if bills and pause:
            time.sleep(pause)  # respect provider rate limits
        path = ROOT / "samples" / name
        if not path.exists():
            raise SystemExit(f"Λείπει το {path.relative_to(ROOT)}: δείτε samples/README.md")
        data = path.read_bytes()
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
    return {
        "model": model,
        "max_edge_px": max_edge,
        "prompt_version": pipeline.PROMPT_VERSION,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bills": bills,
        "totals": totals(bills),
    }


def totals(bills: list[dict]) -> dict:
    ok = [b for b in bills if "error" not in b]
    return {
            "fields_correct": f"{sum(sum(b['correct'].values()) for b in ok)}/{len(FIELDS) * len(bills)}",
            "input_tokens": sum(b["input_tokens"] for b in ok),
            "output_tokens": sum(b["output_tokens"] for b in ok),
            "usd": round(sum((b["cost"] or {}).get("usd") or 0 for b in ok), 8),
            "eur": round(sum((b["cost"] or {}).get("eur") or 0 for b in ok), 8),
    }


def rescore(path: Path) -> dict:
    """Re-apply validate.py and scoring to saved model output: no API calls."""
    res = json.loads(path.read_text(encoding="utf-8"))
    for b in res["bills"]:
        if "error" in b:
            continue
        b["form"], b["warnings"] = build_form(BillFields(**b["extracted_raw"]))
        b["correct"] = score(b["form"], TRUTH[b["file"]])
        b["correct_count"] = f"{sum(b['correct'].values())}/{len(FIELDS)}"
    res["totals"] = totals(res["bills"])
    res["rescored_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return res


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--max-edge", nargs="+", type=int, default=[1568])
    ap.add_argument("--pause", type=float, default=0, help="seconds between calls")
    ap.add_argument("--rescore", action="store_true", help="re-validate saved results, no API calls")
    args = ap.parse_args()
    (ROOT / "results").mkdir(exist_ok=True)
    for model in args.models:
        for edge in args.max_edge:
            path = ROOT / "results" / f"{model}_{edge}px.json"
            res = rescore(path) if args.rescore else bench(model, edge, args.pause)
            path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"-> {path.relative_to(ROOT)}  {res['totals']}")


if __name__ == "__main__":
    main()
