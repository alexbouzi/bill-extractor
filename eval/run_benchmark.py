"""Run every sample bill through each model once and write results/benchmark/<model>_<edge>px[_set].json.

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
from app.schema import schema_for
from app.validate import build_form, digits, norm

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "results" / "benchmark"  # one file per model x image size x test set
LOCAL = ROOT / "eval" / "private" / "results"  # unredacted answers for the real bills (gitignored)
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
    folder = SETS[name][0]
    truth = load_truth(name)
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


def load_truth(name: str) -> dict:
    truth_file = SETS[name][1]
    return {k: v for k, v in json.loads(truth_file.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def bench(model: str, max_edge: int, pause: float = 0, test_set: str = "samples", local: Path = LOCAL,
          prompt_version: str = pipeline.PROMPT_VERSION) -> dict:
    bills = []
    for path, truth in load_set(test_set):
        name = path.name
        if bills and pause:
            time.sleep(pause)  # respect provider rate limits
        data = path.read_bytes()
        try:
            r = pipeline.run(data, model, max_edge, prompt_version=prompt_version)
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
            "response_time_ms": m["model_time_ms"],  # model calls only: comparable across models and runs
            "end_to_end_ms": m["response_time_ms"],
            "input_tokens": m["input_tokens"],
            "output_tokens": m["output_tokens"],
            "api_calls": m["calls"],
            "cost": m["cost"],
            "extracted_raw": r["extracted"],
        })
        print(f"{model} {max_edge}px {name}: {bills[-1]['correct_count']} "
              f"{m['model_time_ms']}ms in={m['input_tokens']} out={m['output_tokens']}")
    if test_set == "private":
        bills = keep_private(bills, model, max_edge, local)
    return {
        "model": model,
        "test_set": test_set,
        "max_edge_px": max_edge,
        "prompt_version": prompt_version,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bills": bills,
        "totals": totals(bills),
    }


def keep_private(bills: list[dict], model: str, max_edge: int, local: Path = LOCAL) -> list[dict]:
    """Save the full answers on this machine only; return what may be published (no personal data)."""
    local.mkdir(parents=True, exist_ok=True)
    (local / f"{model}_{max_edge}px.json").write_text(json.dumps(bills, ensure_ascii=False, indent=2), encoding="utf-8")
    public = [dict(b) for b in bills]
    for b in public:
        if "warnings" in b:
            b["warning_fields"] = sorted({w["field"] for w in b["warnings"]})
        for k in ("form", "warnings", "extracted_raw"):
            b.pop(k, None)
    return public


def totals(bills: list[dict]) -> dict:
    ok = [b for b in bills if "error" not in b]
    return {
            "fields_correct": f"{sum(sum(b['correct'].values()) for b in ok)}/{len(FIELDS) * len(bills)}",
            "input_tokens": sum(b["input_tokens"] for b in ok),
            "output_tokens": sum(b["output_tokens"] for b in ok),
            "usd": round(sum((b["cost"] or {}).get("usd") or 0 for b in ok), 8),
            "eur": round(sum((b["cost"] or {}).get("eur") or 0 for b in ok), 8),
    }


def rescore(path: Path, local_dir: Path = LOCAL) -> dict:
    """Re-apply validate.py and scoring to saved model output: no API calls.

    Real bills are rescored from the local unredacted copy, then redacted again.
    """
    res = json.loads(path.read_text(encoding="utf-8"))
    private = res.get("test_set") == "private"
    local = local_dir / f"{res['model']}_{res['max_edge_px']}px.json"
    if private and not local.exists():
        print(f"skip {path.name}: no local copy of the real bills' answers")
        return res
    bills = json.loads(local.read_text(encoding="utf-8")) if private else res["bills"]
    truth = load_truth("private") if private else TRUTH
    for b in bills:
        if "error" in b:
            continue
        b["form"], b["warnings"] = build_form(schema_for(res.get("prompt_version", ""))(**b["extracted_raw"]))
        b["correct"] = score(b["form"], truth[b["file"].split("__")[0] + ".pdf" if "__" in b["file"] else b["file"]])
        b["correct_count"] = f"{sum(b['correct'].values())}/{len(FIELDS)}"
    res["bills"] = keep_private(bills, res["model"], res["max_edge_px"], local_dir) if private else bills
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
    ap.add_argument("--prompt", default=pipeline.PROMPT_VERSION, help="prompt version, e.g. extract_v5 (default: the app's)")
    ap.add_argument("--out", help="write to results/experiments/<OUT>/ instead of results/benchmark/ (e.g. a new prompt)")
    args = ap.parse_args()
    out = ROOT / "results" / "experiments" / args.out if args.out else BENCH
    local = LOCAL / args.out if args.out else LOCAL  # real bills' full answers: always under eval/private/
    out.mkdir(parents=True, exist_ok=True)
    for model in args.models:
        for edge in args.max_edge:
            suffix = "" if args.test_set == "samples" else f"_{args.test_set}"
            path = out / f"{model}_{edge}px{suffix}.json"
            res = rescore(path, local) if args.rescore else bench(model, edge, args.pause, args.test_set, local, args.prompt)
            path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"-> {path.relative_to(ROOT)}  {res['totals']}")


if __name__ == "__main__":
    main()
