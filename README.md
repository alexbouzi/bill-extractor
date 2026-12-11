# Λογαριασμός ρεύματος → φόρμα σύμβασης

[![tests](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml/badge.svg)](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml)

Ο χρήστης ανεβάζει λογαριασμό ρεύματος (PDF, JPG ή PNG). Ένα γλωσσικό μοντέλο, μέσω API, συμπληρώνει τη φόρμα
(Ονοματεπώνυμο, Διεύθυνση, ΤΚ, Πόλη, Αριθμός παροχής). Ο χρήστης ελέγχει, διορθώνει και υποβάλλει.

## Γρήγορη εκκίνηση (χωρίς εντολές)
1. Χρειάζεται Python 3.11 ή νεότερη ([python.org](https://www.python.org/downloads/)) και ένα κλειδί API:
   Gemini ([aistudio.google.com/apikey](https://aistudio.google.com/apikey), προεπιλογή) ή Anthropic ([console.anthropic.com](https://console.anthropic.com/)).
2. Windows: διπλό κλικ στο **`start.bat`**. Mac/Linux: `./start.sh`.
3. Την πρώτη φορά γίνεται εγκατάσταση (1–2 λεπτά) και ανοίγει το αρχείο `.env`. Επικολλήστε το κλειδί, αποθηκεύστε, κλείστε.
4. Ο browser ανοίγει μόνος του στην εφαρμογή. Ανεβάστε έναν λογαριασμό (PDF, JPG ή PNG).

Με κλειδί μόνο της Anthropic: στο `.env` βάλτε `EXTRACTOR_MODEL=claude-haiku-5-5`.

## Εκτέλεση με εντολές (Windows / PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # βάλε τα κλειδιά API μέσα στο .env
.venv\Scripts\python -m uvicorn app.main:app --port 8001
```
Άνοιξε http://127.0.0.1:8001 (αν το port είναι πιασμένο από άλλο πρόγραμμα, άλλαξε το νούμερο).

Τα κλειδιά διαβάζονται μόνο από μεταβλητές περιβάλλοντος (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`· χρειάζεται μόνο το κλειδί του παρόχου που χρησιμοποιείς). Το `.env` δεν μπαίνει στο git.
Τα μοντέλα αλλάζουν από το `.env`, χωρίς αλλαγή κώδικα. Προεπιλογή: το φθηνό `gemini-3.5-flash-lite` διαβάζει τον λογαριασμό· αν η φόρμα έχει προειδοποίηση σε κρίσιμο πεδίο, τον ξαναδιαβάζει το `gemini-3.8-flash` (`EXTRACTOR_ESCALATION_MODEL`). Αν ένα μοντέλο είναι εκτός λειτουργίας, απαντά το επόμενο της λίστας `EXTRACTOR_FALLBACK_MODEL`. Γιατί αυτή η επιλογή: [`results/SUMMARY.md`](results/SUMMARY.md).

## Tests και benchmark
```powershell
.venv\Scripts\python -m pytest -q                      # offline, χωρίς κλήσεις API
.venv\Scripts\python -m eval.run_benchmark --models gemini-3.5-flash-lite claude-haiku-5-5 --max-edge 1000   # χρειάζεται τα PDF στο samples/
.venv\Scripts\python -m eval.make_variants   # «φωτογραφίες κινητού»
.venv\Scripts\python -m eval.run_benchmark --set variants --models gemini-3.5-flash-lite --max-edge 1000
```
Σύγκριση όλων των μοντέλων σε όλα τα τεστ: [`results/SUMMARY.md`](results/SUMMARY.md) (`python -m eval.summarize`).
Τα αποτελέσματα για τους 3 λογαριασμούς (χρόνος, tokens, κόστος και ο υπολογισμός του) είναι στο `results/`.

## Τεκμηρίωση
- `docs/ARCHITECTURE.md`: πώς δουλεύει
- `docs/DECISIONS.md`: γιατί έγιναν οι επιλογές
- `docs/PART_B.md`: απαντήσεις Μέρους Β
- `CLAUDE.md`: χάρτης του project για AI agents
