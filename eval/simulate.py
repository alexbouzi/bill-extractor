"""Compare model strategies on saved benchmark answers (no API calls).

A cascade calls a cheap model first and a stronger one only when the cheap answer looks risky.
Every strategy is replayed on the same 25 tests from the saved per-model answers, so the numbers
are what each strategy would have produced on those bills, with the app's own rules
(validate.needs_escalation to escalate, validate.merge_escalation to combine the two readings).

Real photos: their full answers stay on the owner's machine (eval/private/results/). Without them,
the published scores are used (correct per field, which fields had a warning): enough to replay
"escalate on ⚠" exactly, but not comparing two models' values (the table says where).

Usage: python -m eval.simulate   (needs results/benchmark/*_1000px*.json)
"""
import json
import math
from pathlib import Path

from app.schema import FORM_FIELDS
from app.validate import CRITICAL_FIELDS, merge_escalation, needs_escalation

ROOT = Path(__file__).resolve().parent.parent
EDGE = 1000
BILLS_PER_MONTH = 30_000
PRICE_2027 = {"gemini-3.8-flash": 2.0}  # 3.8 Flash list price doubles on 2027-01-01


def _from_published(b: dict) -> dict:
    """A redacted real-photo result: no values, only which fields had a warning. An empty field always
    carries a warning ("not found"), so the warnings alone decide escalation the same way."""
    return dict(b, form=None, warnings=[{"field": f} for f in b.get("warning_fields", [])])


def load(model: str, folder: str = "benchmark", local_dir: str = "") -> dict:
    """file name -> bill result, over all test sets.

    folder: "benchmark" or "experiments/<name>" under results/; local_dir: matching subfolder of eval/private/results/.
    """
    out = {}
    for suffix in ("", "_variants"):
        path = ROOT / "results" / folder / f"{model}_{EDGE}px{suffix}.json"
        if path.exists():
            out |= {b["file"]: b for b in json.loads(path.read_text(encoding="utf-8"))["bills"]}
    local = ROOT / "eval" / "private" / "results" / local_dir / f"{model}_{EDGE}px.json"
    published = ROOT / "results" / folder / f"{model}_{EDGE}px_private.json"
    if local.exists():
        out |= {b["file"]: b for b in json.loads(local.read_text(encoding="utf-8"))}
    elif published.exists():
        out |= {b["file"]: _from_published(b) for b in json.loads(published.read_text(encoding="utf-8"))["bills"]}
    return {f: b for f, b in out.items() if "error" not in b}


def is_negative(b: dict) -> bool:
    """The gas bill: a negative test (no electricity supply number to find), reported apart."""
    return "negative test" in b.get("provider", "").lower()


def flagged(warnings: list[dict]) -> set:
    return {w["field"] for w in warnings}


def _escalates(p: dict, check_form: dict | None) -> bool:
    form = p["form"] if p["form"] is not None else {f: "?" for f in FORM_FIELDS}  # empties are in the warnings
    return bool(needs_escalation(form, p["warnings"], check_form))


def _combine(p: dict, s: dict) -> tuple[dict, set]:
    """After escalation the strong model's values stay; merging only adds ⚠ where the cheap one read otherwise."""
    if p["form"] is None or s["form"] is None:  # published scores only: the strong answer's own warnings
        return s["correct"], flagged(s["warnings"])
    _, warnings = merge_escalation(p["form"], s["form"], s["warnings"])
    return s["correct"], flagged(warnings)


def run(name: str, primary: str, escalate: str | None, check: str | None, data: dict) -> dict:
    files = sorted(set.intersection(*(set(data[m]) for m in filter(None, (primary, escalate, check)))))
    res = {"name": name, "bills": 0, "escalated": 0, "wrong": 0, "critical": 0, "silent": 0, "skipped": 0,
           "approx": 0, "electricity": 0, "eur": 0.0, "eur_2027": 0.0, "lats": [], "full_ok": 0, "field_ok": dict.fromkeys(FORM_FIELDS, 0)}
    for f in files:
        p = data[primary][f]
        if check and (p["form"] is None or data[check][f]["form"] is None):
            res["skipped"] += 1  # comparing two models needs their values: not published for real photos
            continue
        res["bills"] += 1
        calls = [primary]
        lat = p["response_time_ms"]
        if check:
            calls.append(check)
            lat = max(lat, data[check][f]["response_time_ms"])  # both run in parallel
        check_form = data[check][f]["form"] if check else None
        correct, warned = p["correct"], flagged(p["warnings"])
        if escalate and _escalates(p, check_form):
            s = data[escalate][f]
            correct, warned = _combine(p, s)
            res["approx"] += p["form"] is None
            calls.append(escalate)
            lat += s["response_time_ms"]
            res["escalated"] += 1
        res["full_ok"] += all(correct.values())
        res["electricity"] += not is_negative(p)
        for field, ok in correct.items():
            res["field_ok"][field] += ok and not is_negative(p)  # per-field accuracy: electricity bills only
            if not ok:
                res["wrong"] += 1
                res["critical"] += field in CRITICAL_FIELDS
                res["silent"] += field not in warned
        for m in calls:
            eur = data[m][f]["cost"]["eur"]
            res["eur"] += eur
            res["eur_2027"] += eur * PRICE_2027.get(m, 1.0)
        res["lats"].append(lat)
    n = res["bills"] or 1
    res["eur_per_ok"] = res["eur"] / res["full_ok"] if res["full_ok"] else float("nan")  # cost per successful task
    for k in ("eur", "eur_2027"):
        res[k] /= n
    lats = sorted(res["lats"]) or [0]
    res["lat"] = sum(lats) / len(lats)
    res["lat_p95"] = lats[math.ceil(0.95 * len(lats)) - 1]  # nearest rank
    res["lat_max"] = lats[-1]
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


def rows() -> list[dict]:
    models = {m for s in STRATEGIES for m in s[1:] if m}
    data = {m: load(m) for m in models}
    return [run(name, *rest, data=data) for name, *rest in STRATEGIES]


def table(results: list[dict] | None = None) -> str:
    results = results or rows()
    notes = []
    if any(r["approx"] for r in results):
        notes.append("Χωρίς τις τοπικές απαντήσεις των πραγματικών φωτογραφιών, σε αυτές δεν αναπαράγεται η ⚠ που "
                     "δείχνει την πρώτη ανάγνωση όταν διαφέρει: τα σιωπηλά λάθη μπορεί στην πράξη να είναι λιγότερα.")
    if any(r["skipped"] for r in results):
        notes.append("Όπου γράφει λιγότερα τεστ, η στρατηγική συγκρίνει τιμές δύο μοντέλων, και οι τιμές των "
                     "πραγματικών φωτογραφιών δεν δημοσιεύονται.")
    out = ["## Στρατηγικές: φθηνό μοντέλο πρώτα, ακριβότερο μόνο όταν χρειάζεται", "",
           "Αναπαραγωγή από τις αποθηκευμένες απαντήσεις (`python -m eval.simulate`), με τους κανόνες της εφαρμογής. "
           f"Κρίσιμα πεδία: {', '.join(sorted(CRITICAL_FIELDS))}. Κλιμάκωση όταν η φόρμα έχει ⚠ σε κρίσιμο πεδίο ή κενό πεδίο "
           "(ή, όπου τρέχουν δύο φθηνά μοντέλα, όταν διαφωνούν σε κρίσιμο πεδίο). Χρόνος = άθροισμα των κλήσεων "
           "(προσομοίωση, όχι μέτρηση της εφαρμογής). p95 με τη μέθοδο nearest rank.", *notes, "",
           "| Στρατηγική | Τεστ | Λάθος πεδία | Κρίσιμα | Σιωπηλά | Κλιμακώσεις | Χρόνος μέσος / p95 / μέγ. | Πλήρως σωστοί | € / λογαριασμό | € / σωστό λογαριασμό | € / μήνα | € / μήνα από 1/1/27 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        out.append(f"| {r['name']} | {r['bills']} | {r['wrong']} | {r['critical']} | {r['silent']} | {r['escalated']}/{r['bills']} "
                   f"| {r['lat'] / 1000:.1f} / {r['lat_p95'] / 1000:.1f} / {r['lat_max'] / 1000:.1f} s "
                   f"| {r['full_ok']}/{r['bills']} | {r['eur']:.5f} | {r['eur_per_ok']:.5f} "
                   f"| {r['eur'] * BILLS_PER_MONTH:.0f} | {r['eur_2027'] * BILLS_PER_MONTH:.0f} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(table())
