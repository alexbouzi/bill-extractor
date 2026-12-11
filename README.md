# Λογαριασμός ρεύματος → φόρμα σύμβασης

[![tests](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml/badge.svg)](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml)

Ο χρήστης ανεβάζει λογαριασμό ρεύματος (PDF, JPG ή PNG). Ένα γλωσσικό μοντέλο, μέσω API, συμπληρώνει τη φόρμα
(Ονοματεπώνυμο, Διεύθυνση, ΤΚ, Πόλη, Αριθμός παροχής). Ο χρήστης ελέγχει, διορθώνει και υποβάλλει.

## Εκτέλεση (Windows / PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # βάλε τα κλειδιά API μέσα στο .env
.venv\Scripts\python -m uvicorn app.main:app --port 8001
```
Άνοιξε http://127.0.0.1:8001 (αν το port είναι πιασμένο από άλλο πρόγραμμα, άλλαξε το νούμερο).

Τα κλειδιά διαβάζονται μόνο από μεταβλητές περιβάλλοντος (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). Το `.env` δεν μπαίνει στο git.
Το μοντέλο αλλάζει με το `EXTRACTOR_MODEL`, χωρίς αλλαγή κώδικα.

## Tests και benchmark
```powershell
.venv\Scripts\python -m pytest -q                      # offline, χωρίς κλήσεις API
.venv\Scripts\python -m eval.run_benchmark --models gemini-3.5-flash-lite claude-haiku-5-5 --max-edge 1000   # χρειάζεται τα PDF στο samples/
.venv\Scripts\python -m eval.make_variants   # «φωτογραφίες κινητού»
.venv\Scripts\python -m eval.run_benchmark --set variants --models gemini-3.5-flash-lite --max-edge 1000
```
Τα αποτελέσματα για τους 3 λογαριασμούς (χρόνος, tokens, κόστος και ο υπολογισμός του) είναι στο `results/`.

## Τεκμηρίωση
- `docs/ARCHITECTURE.md`: πώς δουλεύει
- `docs/DECISIONS.md`: γιατί έγιναν οι επιλογές
- `docs/PART_B.md`: απαντήσεις Μέρους Β
- `CLAUDE.md`: χάρτης του project για AI agents
