"""Build results/SUMMARY.md from results/benchmark/*.json (no API calls).

Every number is computed over the individual test results pooled together (median of all times,
total cost / number of bills), never as an average of per-set averages.
Usage: python -m eval.summarize
"""
import json
import statistics
from collections import defaultdict
from pathlib import Path

from app.validate import CRITICAL_FIELDS
from eval import simulate

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
BENCH = RESULTS / "benchmark"
BILLS_PER_MONTH = 30_000  # ~1,000 bills/day, the volume in the specification
# Columns: the 24 electricity cases come from 6 source bills (3 sample PDFs, 3 real photos);
# the 18 synthetic photos are made from the 3 PDFs, so they are not independent of them.
GROUPS = {"samples": "PDF δείγματα (3)", "variants": "Συνθετικές φωτο από τα ίδια PDF (18)",
          "private": "Πραγματικές φωτο ρεύματος (3)", "negative": "Αρνητικό τεστ: αέριο (1)"}
FIELDS = {"full_name": "Όνομα", "street": "Διεύθυνση", "postal_code": "ΤΚ", "city": "Πόλη", "supply_number": "Αρ. παροχής"}
PRICE_NOTES = {"gemini-3.8-flash": "εισαγωγική τιμή έως 31/12/2026, διπλάσια από 1/1/2027",
}


def load() -> list[dict]:
    runs = []
    for path in sorted(BENCH.glob("*.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        if "max_edge_px" not in r:  # e.g. final_3_bills.json, not a benchmark run
            continue
        r["set"] = r.get("test_set", "samples")
        runs.append(r)
    return runs


def group(run: dict, b: dict) -> str:
    return "negative" if simulate.is_negative(b) else run["set"]


def flagged_fields(b: dict) -> set | None:
    if "warnings" in b:
        return {w["field"] for w in b["warnings"]}
    if "warning_fields" in b:  # real photos: only field names are published
        return set(b["warning_fields"])
    return None


def pct(c: int, t: int) -> str:
    return f"{c}/{t} ({100 * c / t:.0f}%)" if t else "—"


def model_stats(runs: list[dict]) -> dict:
    """One model over all its test sets, from the individual results."""
    per_group = {g: [0, 0] for g in GROUPS}
    lat, field_ok = [], dict.fromkeys(FIELDS, 0)
    st = {"silent": 0, "critical": 0, "errors": 0, "spend": 0.0, "full_ok": 0, "bills": 0, "electricity": 0}
    for run in runs:
        for b in run["bills"]:
            st["bills"] += 1
            if "error" in b:
                st["errors"] += 1
                continue
            g = group(run, b)
            per_group[g][0] += sum(b["correct"].values())
            per_group[g][1] += len(FIELDS)
            st["electricity"] += g != "negative"
            lat.append(b["response_time_ms"])
            st["spend"] += (b["cost"] or {}).get("eur") or 0
            st["full_ok"] += all(b["correct"].values())
            flagged = flagged_fields(b)
            for f, good in b["correct"].items():
                field_ok[f] += good and g != "negative"
                if not good:
                    st["critical"] += f in CRITICAL_FIELDS
                    st["silent"] += flagged is not None and f not in flagged
    lat = sorted(lat) or [0]
    return st | {"per_group": per_group, "field_ok": field_ok, "lat_med": statistics.median(lat) / 1000,
                 "lat_max": lat[-1] / 1000, "eur": st["spend"] / max(st["bills"] - st["errors"], 1)}


def main():
    runs = [r for r in load() if r["max_edge_px"] == 1000]
    models = sorted({r["model"] for r in runs})
    stats = {m: model_stats([r for r in runs if r["model"] == m]) for m in models}
    models.sort(key=lambda m: stats[m]["eur"])
    by = {(r["model"], r["set"]): r for r in runs}

    out = ["# Σύγκριση μοντέλων (παράγεται από `python -m eval.summarize`)", "",
           ("Prompt v3, εικόνα 1000 px (μεγάλη πλευρά), μία κλήση ανά λογαριασμό. ") +
           f"Κόστος/μήνα = κόστος ανά λογαριασμό × {BILLS_PER_MONTH:,} λογαριασμούς. ".replace(",", ".", 1) +
           "Τιμές και ισοτιμία: `app/pricing.json`. "
           "Όλα τα μοντέλα με το ίδιο prompt v3, για δίκαιη σύγκριση. Η εφαρμογή χρησιμοποιεί πλέον το v5, που δοκιμάστηκε "
           "στα δύο μοντέλα της στρατηγικής: [`experiments/prompt_v5`](experiments/prompt_v5/README.md).",
           "", "**Τα τεστ.** 25 αρχεία: 24 περιπτώσεις λογαριασμού ρεύματος (120 πεδία) από 6 αρχικούς λογαριασμούς, "
           "τα 3 δείγματα PDF και 3 πραγματικές φωτογραφίες, και 1 λογαριασμός αερίου ως αρνητικό τεστ. "
           "Οι 18 συνθετικές φωτογραφίες είναι παραλλαγές των ίδιων 3 PDF, άρα δεν είναι ανεξάρτητα δείγματα. "
           "Χρόνος, κόστος και «πλήρως σωστοί» μετρούν και τα 25 αρχεία.",
           "", "**Σιωπηλά λάθη** = λάθος πεδίο χωρίς κίτρινη προειδοποίηση στη φόρμα: ο υπάλληλος δεν έχει λόγο να το ελέγξει. "
           "Τα λάθη με προειδοποίηση τα πιάνει ο άνθρωπος.", "",
           "## Συνολικά", "",
           "| Μοντέλο | " + " | ".join(GROUPS.values()) + " | Κρίσιμα λάθη | Σιωπηλά λάθη | Σφάλματα API | Χρόνος (διάμεσος / μέγ.) | Πλήρως σωστοί λογαριασμοί | € / λογαριασμό | € / σωστό λογαριασμό | € / μήνα |",
           "|---|" + "---|" * (len(GROUPS) + 8)]
    for m in models:
        st = stats[m]
        cells = [pct(*st["per_group"][g]) if st["per_group"][g][1] else "—" for g in GROUPS]
        note = f" ({PRICE_NOTES[m]})" if m in PRICE_NOTES else ""
        out.append(f"| `{m}` | " + " | ".join(cells) +
                   f" | {st['critical']} | {st['silent']} | {st['errors']} | {st['lat_med']:.2f} / {st['lat_max']:.1f} s "
                   f"| {st['full_ok']}/{st['bills']} | {st['eur']:.5f} "
                   f"| {st['spend'] / st['full_ok'] if st['full_ok'] else float('nan'):.5f} | {st['eur'] * BILLS_PER_MONTH:.0f}{note} |")
    out += ["", f"Κρίσιμα πεδία: {', '.join(sorted(CRITICAL_FIELDS))} (λάθος μετρητής, ακίνητο ή πρόσωπο στη σύμβαση). "
            "Χρόνος = χρόνος της κλήσης στο μοντέλο, για να συγκρίνονται τα μοντέλα μεταξύ τους. "
            "€ / σωστό λογαριασμό = όλο το κόστος των τεστ / λογαριασμοί με 5/5 σωστά (κόστος ανά επιτυχημένη εργασία). "
            "Δεν περιλαμβάνει το κόστος του λάθους (διόρθωση ή λάθος σύμβαση): γι' αυτό τα κρίσιμα λάθη μετράνε πρώτα.", ""]

    strategies = None
    try:
        strategies = simulate.rows()
    except (FileNotFoundError, KeyError) as e:
        out += [f"(Η προσομοίωση στρατηγικών δεν έτρεξε: {e})", ""]

    out += ["## Σωστά ανά πεδίο (24 περιπτώσεις ρεύματος)", "",
            "| Μοντέλο ή στρατηγική | " + " | ".join(FIELDS.values()) + " |", "|---|" + "---|" * len(FIELDS)]
    for m in models:
        n = stats[m]["electricity"]
        out.append(f"| `{m}` | " + " | ".join(f"{stats[m]['field_ok'][f]}/{n}" for f in FIELDS) + " |")
    for r in strategies or []:
        out.append(f"| {r['name']} | " + " | ".join(f"{r['field_ok'][f]}/{r['electricity']}" for f in FIELDS) + " |")
    out.append("")
    truth = json.loads((ROOT / "eval" / "ground_truth.json").read_text(encoding="utf-8"))
    out += ["## Λάθη αναλυτικά", "",
            "⚠ = η φόρμα έδειξε προειδοποίηση στο πεδίο. Στις πραγματικές φωτογραφίες δείχνουμε μόνο το πεδίο (προσωπικά δεδομένα).", "",
            "| Μοντέλο | Τεστ | Πεδίο | Έγραψε | Σωστό | Προειδοποίηση |", "|---|---|---|---|---|---|"]
    for m in models:
        for s in ("samples", "variants", "private"):
            for b in by.get((m, s), {}).get("bills", []):
                flagged = flagged_fields(b)
                for f, good in b.get("correct", {}).items():
                    if good:
                        continue
                    key = b["file"].split("__")[0] + ".pdf" if "__" in b["file"] else b["file"]
                    got = b["form"][f] if "form" in b else "—"
                    exp = truth[key][f][0] if key in truth else "—"
                    mark = "—" if flagged is None else ("⚠" if f in flagged else "**σιωπηλό**")
                    out.append(f"| `{m}` | {GROUPS[s].split(' (')[0]}: {b['file']} | {FIELDS[f]} | {got or '(κενό)'} | {exp} | {mark} |")
    out.append("")
    if strategies:
        out += [simulate.table(strategies)]

    kinds = sorted({b["file"].split("__")[1].rsplit(".", 1)[0] for (m, s), r in by.items() if s == "variants" for b in r["bills"]})
    out += ["", "## Συνθετικές φωτογραφίες ανά τύπο (σωστά πεδία από 15)", "",
            "| Μοντέλο | " + " | ".join(kinds) + " |", "|---|" + "---|" * len(kinds)]
    for m in models:
        r = by.get((m, "variants"))
        if not r:
            continue
        score = defaultdict(int)
        for b in r["bills"]:
            score[b["file"].split("__")[1].rsplit(".", 1)[0]] += sum(b.get("correct", {}).values())
        out.append(f"| `{m}` | " + " | ".join(str(score[k]) for k in kinds) + " |")

    out += ["", "Αρχεία: `results/benchmark/<μοντέλο>_<px>px[_variants|_private].json`. Παλαιότερα αποτελέσματα (prompt v2, άλλες αναλύσεις): `results/archive/prompt_v2/`."]
    (RESULTS / "SUMMARY.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
