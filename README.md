# Electricity bill → contract form

[![tests](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml/badge.svg)](https://github.com/alexbouzi/bill-extractor/actions/workflows/tests.yml)

A user uploads a Greek electricity bill (PDF, JPG or PNG). A language model, called through an API, pre-fills the contract form: Full name (Ονοματεπώνυμο), Address (Διεύθυνση), Postal code (ΤΚ), City / Area (Πόλη / Περιοχή) and Supply number (Αριθμός παροχής). The user sees the bill next to the form, checks the fields marked in yellow, corrects them and submits.

> The app UI and the detailed docs are in Greek, like the users, the bills and the brief. Part B answers: [`docs/PART_B.md`](docs/PART_B.md) / [`docs/PART_B.pdf`](docs/PART_B.pdf).

| Deliverable | Where |
|---|---|
| Code | this repo |
| Results for the 3 bills (JSON: time, tokens, €, calculation) | [`results/final_3_bills.json`](results/final_3_bills.json) · explained in [`results/README.md`](results/README.md) |
| Part B (B1–B4) | [`docs/PART_B.md`](docs/PART_B.md) · PDF: [`docs/PART_B.pdf`](docs/PART_B.pdf) |
| Comparison of 7 models on 25 tests | [`results/SUMMARY.md`](results/SUMMARY.md) |

## Results for the 3 bills
| Bill | Correct fields | Models | Time (model) | Input / output tokens | Cost |
|---|---|---|---|---|---|
| logariasmos_1.pdf | 5/5 | 3.5 Flash-Lite | 2.4 s (1.3 s) | 1,766 / 186 | €0.00092 |
| logariasmos_2.pdf | 5/5 | 3.5 Flash-Lite → 3.8 Flash | 5.0 s (4.1 s) | 3,556 / 334 | €0.00265 |
| logariasmos_3.pdf | 5/5 | 3.5 Flash-Lite | 1.8 s (1.4 s) | 1,778 / 202 | €0.00096 |

Time is what the user waited; in brackets, the model calls only. How the cost is calculated, and why the 2nd bill needed a second call: [`results/README.md`](results/README.md).

## Quick start (no commands)
1. You need:
   - Python 3.11 or newer ([python.org](https://www.python.org/downloads/))
   - a **Gemini** API key ([aistudio.google.com/apikey](https://aistudio.google.com/apikey)). This is enough for the default setup.
2. Windows: double-click **`start.bat`**. Mac/Linux: `./start.sh`.
3. The first time, it installs the dependencies (1–2 minutes) and opens the `.env` file. Paste the key after `GEMINI_API_KEY=`, save and close.
4. The browser opens the app. Upload a bill.

With an Anthropic key only: in `.env` set `EXTRACTOR_MODEL=claude-sonnet-5-5` and leave `EXTRACTOR_ESCALATION_MODEL=` empty.

## Run with commands (Windows / PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # put your API key in .env
.venv\Scripts\python -m uvicorn app.main:app --port 8001
```
Open http://127.0.0.1:8001. If the port is taken by another program, change the number.

## Keys and models
- **Keys** are read only from environment variables or `.env` (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), never from the code. `.env` is not committed.
- **Models** are set in `.env`, with no code change. Default:
  1. the cheap `gemini-3.5-flash-lite` reads the bill
  2. if a critical field gets a warning, `gemini-3.8-flash` reads it again (`EXTRACTOR_ESCALATION_MODEL`)
  3. if a model is down, the next one in `EXTRACTOR_FALLBACK_MODEL` answers. A model without a key in `.env` is skipped, and the log says which key is missing. If no model answers within 45 s, the employee fills in the form by hand.
- **Submit:** the server keeps the model's reading (24 hours) and compares the submitted form with it, to count which fields were corrected. The postal code must have 5 digits and the supply number 12 (11 only after confirmation). Submitting the same reading twice is stored once.

  Why this setup: [`docs/DECISIONS.md`](docs/DECISIONS.md) and [`results/SUMMARY.md`](results/SUMMARY.md).

## How it was tested
Not only on the 3 PDFs. Every model ran on the same **25 tests (125 fields)**:
- the **3 PDFs** of the exercise
- **18 synthetic "phone photos"** made from the same PDFs: tilt, perspective, blur, shadow, rotated 90°, and a "bad photo" with all of them
- **4 real bills** photographed by us, one of them a gas bill as a negative test.

The exercise files and the real bills are not in the repo ([`samples/README.md`](samples/README.md)). For the real bills only the scores are published.

```powershell
.venv\Scripts\python -m pytest -q                       # offline tests, no API calls (also run on GitHub Actions)
.venv\Scripts\python -m eval.final_results              # the 3 bills with the app's setup (needs the PDFs in samples/)
.venv\Scripts\python -m eval.make_variants              # builds the "phone photos" from the PDFs
.venv\Scripts\python -m eval.run_benchmark --set variants --models gemini-3.5-flash-lite --max-edge 1000
.venv\Scripts\python -m eval.summarize                  # comparison table + strategies, no API calls
```

## Documentation (in Greek)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): how it works, with a diagram
- [`docs/DECISIONS.md`](docs/DECISIONS.md): why each choice was made
- [`docs/PART_B.md`](docs/PART_B.md): Part B answers (PDF: `python docs/build_pdf.py`)
- [`CLAUDE.md`](CLAUDE.md) and `.claude/skills/`: project map for AI agents (in English)

## Notes
- This is a demo: local SQLite, no login. The production setup (Cloud Run, PostgreSQL, CRM) is described in Part B, B2.
- PDF rendering uses PyMuPDF, which is AGPL. Fine for this demo; production would need its commercial licence or another renderer.
