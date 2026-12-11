"""Build results/SUMMARY.md from results/*.json (no API calls).

Usage: python -m eval.summarize
"""
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
BILLS_PER_MONTH = 30_000  # ~1,000 bills/day, the volume in the brief
SETS = {"samples": "PDF άσκησης (3)", "variants": "Συνθετικές φωτο (18)", "private": "Πραγματικές φωτο (4)"}
FIELDS = {"full_name": "Όνομα", "street": "Διεύθυνση", "postal_code": "ΤΚ", "city": "Πόλη", "supply_number": "Αρ. παροχής"}
PRICE_NOTES = {"gemini-3.8-flash": "εισαγωγική τιμή έως 31/12/2026, διπλάσια από 1/1/2027",
               "gemini-3.1-flash-lite": "preview: η τιμή μπορεί να αλλάξει",
}


def load() -> list[dict]:
    runs = []
    for path in sorted(RESULTS.glob("*.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        r["set"] = r.get("test_set", "samples")
        runs.append(r)
    return runs


def stats(run: dict) -> dict:
    ok = [b for b in run["bills"] if "error" not in b]
    wrong = silent = 0
    for b in ok:
        flagged = {w["field"] for w in b.get("warnings", [])}
        for f, good in b["correct"].items():
            if not good:
                wrong += 1
                # private results drop warnings (personal data), so silent errors are unknown there
                silent += "warnings" in b and f not in flagged
    lat = [b["response_time_ms"] for b in ok] or [0]
    eur = run["totals"]["eur"] / len(ok) if ok else 0
    return {
        "correct": sum(sum(b["correct"].values()) for b in ok),
        "total": len(run["bills"]) * len(FIELDS),
        "silent": silent if run["set"] != "private" else None,
        "errors": len(run["bills"]) - len(ok),
        "lat_med": statistics.median(lat) / 1000, "lat_max": max(lat) / 1000,
        "eur": eur,
    }


def pct(c: int, t: int) -> str:
    return f"{c}/{t} ({100 * c / t:.0f}%)" if t else "—"


def main():
    runs = [r for r in load() if r["max_edge_px"] == 1000]
    models = sorted({r["model"] for r in runs}, key=lambda m: min(stats(r)["eur"] for r in runs if r["model"] == m))
    by = {(r["model"], r["set"]): r for r in runs}

    out = ["# Σύγκριση μοντέλων (παράγεται από `python -m eval.summarize`)", "",
           "Prompt v3, εικόνα 1000 px (μεγάλη πλευρά), μία κλήση ανά λογαριασμό. "
           f"Κόστος/μήνα = κόστος ανά λογαριασμό × {BILLS_PER_MONTH:,} λογαριασμούς. ".replace(",", ".") +
           "Τιμές και ισοτιμία: `app/pricing.json`. Το `gemini-2.5-flash-lite` δεν δοκιμάστηκε: η Google δεν το δίνει πλέον σε νέους λογαριασμούς (404).",
           "", "**Σιωπηλά λάθη** = λάθος πεδίο χωρίς κίτρινη προειδοποίηση στη φόρμα: ο υπάλληλος δεν έχει λόγο να το ελέγξει. "
           "Τα λάθη με προειδοποίηση τα πιάνει ο άνθρωπος.", "",
           "## Συνολικά", "",
           "| Μοντέλο | " + " | ".join(SETS.values()) + " | Σιωπηλά λάθη* | Σφάλματα API | Χρόνος (διάμεσος / μέγ.) | € / λογαριασμό | € / μήνα |",
           "|---|" + "---|" * (len(SETS) + 5)]
    for m in models:
        cells, silent, errors, lats, eurs = [], 0, 0, [], []
        for s in SETS:
            r = by.get((m, s))
            if not r:
                cells.append("—")
                continue
            st = stats(r)
            cells.append(pct(st["correct"], st["total"]))
            silent += st["silent"] or 0
            errors += st["errors"]
            lats.append((st["lat_med"], st["lat_max"]))
            if st["eur"]:
                eurs.append(st["eur"])
        eur = statistics.mean(eurs) if eurs else 0
        med = statistics.median(x for x, _ in lats)
        mx = max(y for _, y in lats)
        note = f" ({PRICE_NOTES[m]})" if m in PRICE_NOTES else ""
        out.append(f"| `{m}` | " + " | ".join(cells) +
                   f" | {silent} | {errors} | {med:.1f} / {mx:.1f} s | {eur:.5f} | {eur * BILLS_PER_MONTH:.0f}{note} |")
    out += ["", "\\* Στα PDF και στις συνθετικές φωτογραφίες (στις πραγματικές δεν κρατάμε τις προειδοποιήσεις, γιατί έχουν προσωπικά δεδομένα).", ""]

    out += ["## Ποιο πεδίο χάνει κάθε μοντέλο (όλα τα τεστ μαζί)", "",
            "| Μοντέλο | " + " | ".join(FIELDS.values()) + " |", "|---|" + "---|" * len(FIELDS)]
    for m in models:
        miss = defaultdict(int)
        for s in SETS:
            for b in by.get((m, s), {}).get("bills", []):
                for f, good in b.get("correct", {}).items():
                    miss[f] += not good
        out.append(f"| `{m}` | " + " | ".join(str(miss[f]) for f in FIELDS) + " |")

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

    out += ["", "Αρχεία: `results/<μοντέλο>_<px>px[_variants|_private].json`. Παλαιότερα αποτελέσματα (prompt v2, άλλες αναλύσεις): `results/prompt_v2/`."]
    (RESULTS / "SUMMARY.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
