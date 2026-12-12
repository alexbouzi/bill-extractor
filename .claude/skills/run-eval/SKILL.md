---
name: run-eval
description: Run the live benchmark on the sample bills and refresh results/*.json. Use when a prompt, model, preprocessing or price changes.
---

1. Make sure `.env` has the keys for the models you run. Each run is one live call per bill, per model, per edge (it costs money; tell the user how many calls first).
2. If prices or the EUR rate changed, update `app/pricing.json` (value, `checked` date, source) before running.
3. Run: `.venv/Scripts/python -m eval.run_benchmark --models <model ids> --max-edge 1000`
   (resolution sweep: `--max-edge 1568 1200 1000 800`; phone photos: `python -m eval.make_variants` then `--set variants`; old results go to `results/archive/prompt_<old>/` when the prompt changes).
4. Output: `results/benchmark/<model>_<edge>px[_set].json` (try a new prompt first with `--out <name>` → `results/experiments/<name>/`), with per-bill form, correct fields, latency, tokens, cost and the calculation.
5. A field marked false: compare `extracted_raw` with `eval/ground_truth.json` before changing the prompt. Fix the prompt only with rules that hold for any Greek bill, never for one sample.
