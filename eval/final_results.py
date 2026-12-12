"""Deliverable of Part A: the 3 exercise bills through the app's own configuration.

Writes results/final_3_bills.json: per bill the form, response time, input/output tokens and the
cost in EUR from the provider's public price list, with the calculation written out.
Usage: python -m eval.final_results   (live API calls, about EUR 0.005)
"""
import json
from datetime import datetime, timezone

from dotenv import load_dotenv

from app import pipeline, pricing
from eval.run_benchmark import FIELDS, ROOT, load_set, score

OUT = ROOT / "results" / "final_3_bills.json"


def bill_entry(name: str, r: dict, truth: dict) -> dict:
    m = r["meta"]
    s = score(r["form"], truth)
    return {
        "file": name,
        "form": r["form"],
        "warnings": r["warnings"],
        "correct_vs_ground_truth": f"{sum(s.values())}/{len(FIELDS)}",
        "models_called": m["models_called"],
        "escalated_because": m["escalated"],
        "response_time_ms": m["response_time_ms"],
        "model_time_ms": m["model_time_ms"],
        "input_tokens": m["input_tokens"],
        "output_tokens": m["output_tokens"],
        "cost_usd": m["cost"]["usd"],
        "cost_eur": m["cost"]["eur"],
        "calculation": m["cost"]["calculation"],
    }


def build(entries: list[dict], config: dict) -> dict:
    used = sorted({mod for e in entries for mod in e["models_called"]})
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "app_config": config,
        "prompt_version": pipeline.PROMPT_VERSION,
        "how_to_read": ("response_time_ms = what the user waits for: from receiving the file to the filled form "
                        "(image preparation, retries and every model call included). model_time_ms = the "
                        "successful model call(s) only. cost = input_tokens × input price + "
                        "output_tokens × output price, per call, converted to EUR with the ECB rate below. "
                        "A bill escalated to the stronger model lists both calls."),
        "prices_usd_per_1m_tokens": {mod: {k: pricing.PRICES["models"][mod][k] for k in
                                           ("input_usd_per_mtok", "output_usd_per_mtok", "source", "checked")}
                                     for mod in used if mod in pricing.PRICES["models"]},
        "usd_to_eur": pricing.PRICES["usd_to_eur"],
        "bills": entries,
        "totals": {
            "bills": len(entries),
            "fields_correct": f"{sum(int(e['correct_vs_ground_truth'].split('/')[0]) for e in entries)}/{len(FIELDS) * len(entries)}",
            "input_tokens": sum(e["input_tokens"] for e in entries),
            "output_tokens": sum(e["output_tokens"] for e in entries),
            "cost_eur": round(sum(e["cost_eur"] for e in entries), 8),
            "avg_response_time_ms": round(sum(e["response_time_ms"] for e in entries) / len(entries)),
        },
    }


def main():
    load_dotenv(ROOT / ".env")
    config = pipeline.settings()
    entries = []
    for path, truth in load_set("samples"):
        r = pipeline.run(path.read_bytes(), **config)
        entries.append(bill_entry(path.name, r, truth))
        e = entries[-1]
        print(f"{path.name}: {e['correct_vs_ground_truth']} {e['models_called']} {e['response_time_ms']} ms €{e['cost_eur']:.6f}")
    OUT.write_text(json.dumps(build(entries, config), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"-> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
