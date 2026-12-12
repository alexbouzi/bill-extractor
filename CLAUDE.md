# bill-extractor: agent map

Greek electricity bill (PDF/JPG/PNG) → LLM → 5-field contract form → user corrects → submit.
Read only the file you need; this map says which.

## Where things are
| Need to change… | File |
|---|---|
| What the model is told | `app/prompts/extract_v3.md` (current; new version = new file, bump `PROMPT_VERSION` in `app/pipeline.py`) |
| Fields returned by the model | `app/schema.py` (`BillFields`) |
| Model call for Claude / Gemini / OpenAI | `app/providers/{claude,gemini,openai}_provider.py` |
| Add a model or provider | skill `.claude/skills/add-provider` |
| Image size / PDF pages sent | `app/preprocess.py` |
| Rules after the model (format, warnings) | `app/validate.py` |
| Page-1-then-all-pages, fallback chain, cheap-then-escalate | `app/pipeline.py` (shared by web app and benchmark); escalation rule `app/validate.py::needs_escalation` |
| Compare strategies offline | `eval/simulate.py` (used by `eval/summarize.py`) |
| Prices, EUR rate | `app/pricing.json` |
| HTTP endpoints, upload limits, log line per request | `app/main.py` · UI: `app/static/index.html` |
| Stored submissions | `app/storage.py` (SQLite, file never stored, only known meta keys) |
| One-click start for reviewers | `run.py` (+ `start.bat`, `start.sh`) |
| Model comparison table | `eval/summarize.py` reads `results/benchmark/*.json` → `results/SUMMARY.md` |
| Try a new prompt/model without touching the comparison | `python -m eval.run_benchmark --out <name>` → `results/experiments/<name>/` |
| Old runs (earlier prompts) | `results/archive/` |
| Part A deliverable (3 bills, app config) | `eval/final_results.py` → `results/final_3_bills.json` |
| Part B answers / PDF | `docs/PART_B.md` → `python docs/build_pdf.py` |
| Benchmark, ground truth | `eval/` · skill `.claude/skills/run-eval` |
| Why things are the way they are | `docs/DECISIONS.md` |
| Cut LLM cost / tokens | global skill `llm-cost-optimization`; what was applied here: `docs/DECISIONS.md` §15 |

## Tests (`tests/`, offline, fake provider from `tests/fakes.py`)
| Area | File |
|---|---|
| Rules after the model | `test_validate.py` |
| File → images, page cap, broken files | `test_preprocess.py` |
| Fallback, escalation, timing | `test_pipeline.py` |
| Endpoints, submit limits, logs | `test_api.py` |
| SDK adapters (retries, usage) | `test_providers.py` |
| eval scripts, launcher | `test_eval.py` |

## Debugging
- App logs one line per upload: `extract id=<request_id> kind pages model called escalated failed_models warnings tokens eur time_ms model_ms`. No personal data in logs.
- The UI meta and the stored submission carry the same `request_id`.

## Commands
- Tests (offline, free): `.venv/Scripts/python -m pytest -q`
- App: `.venv/Scripts/python -m uvicorn app.main:app --reload --port 8001` → http://127.0.0.1:8001
- Benchmark (live API, costs money): see run-eval skill

## Rules
- Keys only in `.env` (gitignored). Never in code, logs or results.
- Tests never call a real API: use the fakes in `tests/fakes.py`.
- Supply (property) address wins over mailing address: the contract is for the supply.
- Keep token use low: page 1 only by default, shrink images, never enlarge.
- Code and comments in English; user-facing text and docs in Greek.
