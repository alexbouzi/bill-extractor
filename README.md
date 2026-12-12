# Λογαριασμός ρεύματος → φόρμα σύμβασης

[![tests](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml/badge.svg)](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml)

Ο χρήστης ανεβάζει λογαριασμό ρεύματος (PDF, JPG ή PNG). Ένα γλωσσικό μοντέλο, μέσω API, συμπληρώνει τη φόρμα: Ονοματεπώνυμο, Διεύθυνση, ΤΚ, Πόλη / Περιοχή, Αριθμός παροχής. Ο χρήστης βλέπει τον λογαριασμό δίπλα στη φόρμα, ελέγχει τα κίτρινα πεδία, διορθώνει και υποβάλλει.

| Παραδοτέο | Πού |
|---|---|
| Κώδικας | αυτό το repo |
| Αποτελέσματα των 3 λογαριασμών (JSON: χρόνος, tokens, €, υπολογισμός) | [`results/final_3_bills.json`](results/final_3_bills.json) · επεξήγηση στο [`results/README.md`](results/README.md) |
| Μέρος Β (B1–B4) | [`docs/PART_B.md`](docs/PART_B.md) · PDF: [`docs/PART_B.pdf`](docs/PART_B.pdf) |
| Σύγκριση 7 μοντέλων σε 25 τεστ | [`results/SUMMARY.md`](results/SUMMARY.md) |

## Αποτελέσματα των 3 λογαριασμών
| Λογαριασμός | Σωστά πεδία | Μοντέλα | Χρόνος (μοντέλο) | Tokens εισόδου / εξόδου | Κόστος |
|---|---|---|---|---|---|
| logariasmos_1.pdf | 5/5 | 3.5 Flash-Lite | 2,4 s (1,3 s) | 1.766 / 186 | €0,00092 |
| logariasmos_2.pdf | 5/5 | 3.5 Flash-Lite → 3.8 Flash | 5,0 s (4,1 s) | 3.556 / 334 | €0,00265 |
| logariasmos_3.pdf | 5/5 | 3.5 Flash-Lite | 1,8 s (1,4 s) | 1.778 / 202 | €0,00096 |

Χρόνος: ό,τι περίμενε ο χρήστης, και σε παρένθεση μόνο το μοντέλο. Πώς βγαίνει το κόστος και γιατί ο 2ος χρειάστηκε δεύτερη κλήση: [`results/README.md`](results/README.md).

## Γρήγορη εκκίνηση (χωρίς εντολές)
1. Χρειάζεστε:
   - Python 3.11 ή νεότερη ([python.org](https://www.python.org/downloads/))
   - ένα κλειδί **Gemini** ([aistudio.google.com/apikey](https://aistudio.google.com/apikey)). Αυτό αρκεί για την προεπιλογή.
2. Windows: διπλό κλικ στο **`start.bat`**. Mac/Linux: `./start.sh`.
3. Την πρώτη φορά γίνεται εγκατάσταση (1–2 λεπτά) και ανοίγει το αρχείο `.env`. Επικολλήστε το κλειδί στο `GEMINI_API_KEY=`, αποθηκεύστε και κλείστε.
4. Ο browser ανοίγει μόνος του στην εφαρμογή. Ανεβάστε έναν λογαριασμό.

Με κλειδί μόνο της Anthropic: στο `.env` βάλτε `EXTRACTOR_MODEL=claude-sonnet-5-5` και αφήστε κενό το `EXTRACTOR_ESCALATION_MODEL=`.

## Εκτέλεση με εντολές (Windows / PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # βάλτε το κλειδί API μέσα στο .env
.venv\Scripts\python -m uvicorn app.main:app --port 8001
```
Ανοίξτε το http://127.0.0.1:8001. Αν το port είναι πιασμένο από άλλο πρόγραμμα, αλλάξτε το νούμερο.

## Κλειδιά και μοντέλα
- **Κλειδιά:** διαβάζονται μόνο από μεταβλητές περιβάλλοντος ή από το `.env` (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), ποτέ από τον κώδικα. Το `.env` δεν μπαίνει στο git.
- **Μοντέλα:** αλλάζουν από το `.env`, χωρίς αλλαγή κώδικα. Προεπιλογή:
  1. το φθηνό `gemini-3.5-flash-lite` διαβάζει τον λογαριασμό
  2. αν η φόρμα έχει προειδοποίηση σε κρίσιμο πεδίο, τον ξαναδιαβάζει το `gemini-3.8-flash` (`EXTRACTOR_ESCALATION_MODEL`)
  3. αν ένα μοντέλο είναι εκτός λειτουργίας, απαντά το επόμενο της λίστας `EXTRACTOR_FALLBACK_MODEL`. Μοντέλο χωρίς κλειδί στο `.env` παραλείπεται, και το log γράφει ποιο κλειδί λείπει. Αν δεν απαντήσει κανένα μέσα σε 45 s, ο υπάλληλος συμπληρώνει τη φόρμα με το χέρι.
- **Υποβολή:** ο server κρατά την ανάγνωση του μοντέλου (24 ώρες) και συγκρίνει με αυτή τη φόρμα που υποβάλλεται, για να μετρήσει ποια πεδία διορθώθηκαν. Ο ΤΚ πρέπει να έχει 5 ψηφία και ο αριθμός παροχής 12 (11 μόνο με επιβεβαίωση). Δεύτερη υποβολή της ίδιας ανάγνωσης δεν γράφεται δεύτερη φορά.

  Γιατί αυτή η επιλογή: [`docs/DECISIONS.md`](docs/DECISIONS.md) και [`results/SUMMARY.md`](results/SUMMARY.md).

## Πώς το ελέγξαμε
Όχι μόνο στα 3 PDF. Όλα τα μοντέλα έτρεξαν στα ίδια **25 τεστ (125 πεδία)**:
- **3 PDF** της άσκησης
- **18 τεχνητές «φωτογραφίες κινητού»** από τα ίδια PDF: κλίση, προοπτική, θόλωμα, σκιά, γυρισμένη 90°, και «κακή φωτογραφία» με όλα μαζί
- **4 πραγματικοί λογαριασμοί** που φωτογραφίσαμε εμείς, ανάμεσά τους ένας λογαριασμός αερίου ως αρνητικό τεστ.

Τα αρχεία της άσκησης και οι πραγματικοί λογαριασμοί δεν ανεβαίνουν στο repo ([`samples/README.md`](samples/README.md)). Από τους πραγματικούς δημοσιεύονται μόνο βαθμολογίες.

```powershell
.venv\Scripts\python -m pytest -q                       # offline tests, χωρίς κλήσεις API (τρέχουν και στο GitHub Actions)
.venv\Scripts\python -m eval.final_results              # οι 3 λογαριασμοί με τη ρύθμιση της εφαρμογής (θέλει τα PDF στο samples/)
.venv\Scripts\python -m eval.make_variants              # φτιάχνει τις «φωτογραφίες κινητού» από τα PDF
.venv\Scripts\python -m eval.run_benchmark --set variants --models gemini-3.5-flash-lite --max-edge 1000
.venv\Scripts\python -m eval.summarize                  # πίνακας σύγκρισης + στρατηγικές, χωρίς κλήσεις API
```

## Τεκμηρίωση
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): πώς δουλεύει, με διάγραμμα
- [`docs/DECISIONS.md`](docs/DECISIONS.md): γιατί έγιναν οι επιλογές
- [`docs/PART_B.md`](docs/PART_B.md): απαντήσεις Μέρους Β (PDF: `python docs/build_pdf.py`)
- [`CLAUDE.md`](CLAUDE.md) και `.claude/skills/`: χάρτης του project για AI agents
