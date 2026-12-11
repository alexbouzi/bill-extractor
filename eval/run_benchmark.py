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


# Test sets: folder of files + ground truth. Variant "logariasmos_1__blur.jpg" uses the truth of "logariasmos_1.pdf".
SETS = {
    "samples": (ROOT / "samples", ROOT / "eval" / "ground_truth.json"),
    "variants": (ROOT / "eval" / "variants", ROOT / "eval" / "ground_truth.json"),
    "private": (ROOT / "eval" / "private", ROOT / "eval" / "private" / "truth.json"),  # real bills, never published
}


def load_set(name: str) -> list[tuple[Path, dict]]:
    folder, truth_file = SETS[name]
    truth = {k: v for k, v in json.loads(truth_file.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    if name != "variants":
        files = [folder / k for k in truth]
        missing = [f for f in files if not f.exists()]
        if missing:
            raise SystemExit(f"Λείπουν: {', '.join(f.name for f in missing)} (δείτε samples/README.md)")
        return [(f, truth[f.name]) for f in files]
    files = sorted(folder.glob("*.jpg"))
    if not files:
        raise SystemExit("Δεν υπάρχουν παραλλαγές: τρέξτε πρώτα python -m eval.make_variants")
    return [(f, truth[f.name.split("__")[0] + ".pdf"]) for f in files]


def truth_for(name: str) -> dict:
    return TRUTH[name.split("__")[0] + ".pdf" if "__" in name else name]


def bench(model: str, max_edge: int, pause: float = 0, test_set: str = "samples") -> dict:
    bills = []
    for path, truth in load_set(test_set):
        name = path.name
        if bills and pause:
            time.sleep(pause)  # respect provider rate limits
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
            "provider": truth.get("provider", ""),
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
    if test_set == "private":
        # Full answers stay on this machine (gitignored) for offline analysis.
        local = ROOT / "eval" / "private" / "results"
        local.mkdir(exist_ok=True)
        (local / f"{model}_{max_edge}px.json").write_text(json.dumps(bills, ensure_ascii=False, indent=2), encoding="utf-8")
        # Published results: scores, costs and which fields were flagged; no personal data.
        bills = [dict(b) for b in bills]
        for b in bills:
            if "warnings" in b:
                b["warning_fields"] = sorted({w["field"] for w in b["warnings"]})
            for k in ("form", "warnings", "extracted_raw"):
                b.pop(k, None)
    return {
        "model": model,
        "test_set": test_set,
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
        b["correct"] = score(b["form"], truth_for(b["file"]))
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
    ap.add_argument("--set", dest="test_set", choices=list(SETS), default="samples")
    ap.add_argument("--rescore", action="store_true", help="re-validate saved results, no API calls")
    args = ap.parse_args()
    (ROOT / "results").mkdir(exist_ok=True)
    for model in args.models:
        for edge in args.max_edge:
            suffix = "" if args.test_set == "samples" else f"_{args.test_set}"
            path = ROOT / "results" / f"{model}_{edge}px{suffix}.json"
            res = rescore(path) if args.rescore else bench(model, edge, args.pause, args.test_set)
            path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"-> {path.relative_to(ROOT)}  {res['totals']}")


if __name__ == "__main__":
    main()
