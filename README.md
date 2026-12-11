# Λογαριασμός ρεύματος → φόρμα σύμβασης

Ο χρήστης ανεβάζει λογαριασμό ρεύματος (PDF, JPG ή PNG). Ένα γλωσσικό μοντέλο, μέσω API, συμπληρώνει τη φόρμα
(Ονοματεπώνυμο, Διεύθυνση, ΤΚ, Πόλη, Αριθμός παροχής). Ο χρήστης ελέγχει, διορθώνει και υποβάλλει.

## Εκτέλεση (Windows / PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # βάλε τα κλειδιά API μέσα στο .env
.venv\Scripts\python -m uvicorn app.main:app
```
Άνοιξε http://127.0.0.1:8000.

Τα κλειδιά διαβάζονται μόνο από μεταβλητές περιβάλλοντος (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). Το `.env` δεν μπαίνει στο git.
Το μοντέλο αλλάζει με το `EXTRACTOR_MODEL`, χωρίς αλλαγή κώδικα.

## Tests και benchmark
```powershell
.venv\Scripts\python -m pytest -q                      # offline, χωρίς κλήσεις API
.venv\Scripts\python -m eval.run_benchmark --models claude-haiku-5-5 claude-sonnet-5-5
```
Τα αποτελέσματα για τους 3 λογαριασμούς (χρόνος, tokens, κόστος και ο υπολογισμός του) είναι στο `results/`.

## Τεκμηρίωση
- `docs/ARCHITECTURE.md`: πώς δουλεύει
- `docs/DECISIONS.md`: γιατί έγιναν οι επιλογές
- `docs/PART_B.md`: απαντήσεις Μέρους Β
- `CLAUDE.md`: χάρτης του project για AI agents
