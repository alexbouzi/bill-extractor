"""Compare model strategies on saved benchmark answers (no API calls).

A cascade calls a cheap model first and a stronger one only when the cheap answer looks risky.
Every strategy is replayed on the same 25 tests from the saved per-model answers, so the numbers
are what each strategy would have produced on those bills.

Usage: python -m eval.simulate   (needs results/benchmark/*_1000px*.json; real photos also need eval/private/results/)
"""
import json
from pathlib import Path

from app.validate import CRITICAL_FIELDS, needs_escalation

ROOT = Path(__file__).resolve().parent.parent
EDGE = 1000
BILLS_PER_MONTH = 30_000
PRICE_2027 = {"gemini-3.8-flash": 2.0}  # 3.8 Flash list price doubles on 2027-01-01


def load(model: str, folder: str = "benchmark", local_dir: str = "") -> dict:
    """file name -> bill result, over all test sets (real photos from the local, unredacted copy).

    folder: "benchmark" or "experiments/<name>" under results/; local_dir: matching subfolder of eval/private/results/.
    """
    out = {}
    for suffix in ("", "_variants"):
        path = ROOT / "results" / folder / f"{model}_{EDGE}px{suffix}.json"
        if path.exists():
            out |= {b["file"]: b for b in json.loads(path.read_text(encoding="utf-8"))["bills"]}
    local = ROOT / "eval" / "private" / "results" / local_dir / f"{model}_{EDGE}px.json"
    if local.exists():
        out |= {b["file"]: b for b in json.loads(local.read_text(encoding="utf-8"))}
    return out


def flagged(b: dict) -> set:
    return {w["field"] for w in b.get("warnings", [])}


def run(name: str, primary: str, escalate: str | None, check: str | None, data: dict) -> dict:
    files = sorted(set.intersection(*(set(data[m]) for m in filter(None, (primary, escalate, check)))))
    res = {"name": name, "bills": len(files), "escalated": 0, "wrong": 0, "critical": 0, "silent": 0,
           "eur": 0.0, "eur_2027": 0.0, "lat": 0.0, "full_ok": 0}
    for f in files:
        p = data[primary][f]
        calls = [primary]
        lat = p["response_time_ms"]
        if check:
            calls.append(check)
            lat = max(lat, data[check][f]["response_time_ms"])  # both run in parallel
        check_form = data[check][f]["form"] if check else None
        final = p
        if escalate and needs_escalation(p["form"], p["warnings"], check_form):
            final = data[escalate][f]
            calls.append(escalate)
            lat += final["response_time_ms"]
            res["escalated"] += 1
        res["full_ok"] += all(final["correct"].values())
        for field, ok in final["correct"].items():
            if not ok:
                res["wrong"] += 1
                res["critical"] += field in CRITICAL_FIELDS
                res["silent"] += field not in flagged(final)
        for m in calls:
            eur = data[m][f]["cost"]["eur"]
            res["eur"] += eur
            res["eur_2027"] += eur * PRICE_2027.get(m, 1.0)
        res["lat"] += lat
    n = res["bills"] or 1
    res["eur_per_ok"] = res["eur"] / res["full_ok"] if res["full_ok"] else float("nan")  # cost per successful task
    for k in ("eur", "eur_2027", "lat"):
        res[k] /= n
    return res


STRATEGIES = [
    ("Μόνο 3.5 Flash-Lite", "gemini-3.5-flash-lite", None, None),
    ("Μόνο 3.8 Flash", "gemini-3.8-flash", None, None),
    ("3.5 Flash-Lite → 3.8 αν ⚠ σε κρίσιμο πεδίο", "gemini-3.5-flash-lite", "gemini-3.8-flash", None),
    ("3.1 Flash-Lite → 3.8 αν ⚠ σε κρίσιμο πεδίο", "gemini-3.1-flash-lite", "gemini-3.8-flash", None),
    ("3.5 + 3.1 μαζί → 3.8 αν ⚠ ή διαφωνούν", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.1-flash-lite"),
    ("Haiku → 3.8 αν ⚠ σε κρίσιμο πεδίο", "claude-haiku-5-5", "gemini-3.8-flash", None),
    ("GPT-6 Luna → 3.8 αν ⚠ σε κρίσιμο πεδίο", "gpt-6-luna", "gemini-3.8-flash", None),
    ("3.5 Flash-Lite → GPT-6.1 Terra αν ⚠ (άλλη εταιρεία)", "gemini-3.5-flash-lite", "gpt-6.1-terra", None),
]


def table() -> str:
    models = {m for s in STRATEGIES for m in s[1:] if m}
    data = {m: load(m) for m in models}
    rows = [run(name, *rest, data=data) for name, *rest in STRATEGIES]
    out = ["## Στρατηγικές: φθηνό μοντέλο πρώτα, ακριβότερο μόνο όταν χρειάζεται", "",
           f"Αναπαραγωγή στα ίδια {rows[0]['bills']} τεστ από τις αποθηκευμένες απαντήσεις (`python -m eval.simulate`). "
           f"Κρίσιμα πεδία: {', '.join(sorted(CRITICAL_FIELDS))}. Κλιμάκωση όταν η φόρμα έχει ⚠ σε κρίσιμο πεδίο ή κενό πεδίο "
           "(ή, όπου τρέχουν δύο φθηνά μοντέλα, όταν διαφωνούν σε κρίσιμο πεδίο).", "",
           "| Στρατηγική | Λάθος πεδία | Κρίσιμα | Σιωπηλά | Κλιμακώσεις | Χρόνος (μέσος) | Πλήρως σωστοί | € / λογαριασμό | € / σωστό λογαριασμό | € / μήνα | € / μήνα από 1/1/27 |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['name']} | {r['wrong']} | {r['critical']} | {r['silent']} | {r['escalated']}/{r['bills']} "
                   f"| {r['lat'] / 1000:.1f} s | {r['full_ok']}/{r['bills']} | {r['eur']:.5f} | {r['eur_per_ok']:.5f} "
                   f"| {r['eur'] * BILLS_PER_MONTH:.0f} "
                   f"| {r['eur_2027'] * BILLS_PER_MONTH:.0f} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(table())
