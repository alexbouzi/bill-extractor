---
name: add-provider
description: Add a new LLM model or provider to the extractor. Use when asked to try or switch to another model.
---

- **New model of an existing provider:** add its settings to `MODEL_SETTINGS` in the provider file (if any) and its prices to `app/pricing.json`. Nothing else.
- **New provider:**
  1. Create `app/providers/<name>_provider.py` with a class that has `model` and `extract(images: list[bytes], prompt: str) -> ExtractionResult` (see `app/providers/base.py`). Use the provider's official SDK and its structured-output / JSON-schema mode with `BillFields`.
  2. Count thinking/reasoning tokens as output tokens (they are billed).
  3. Raise `ExtractionError` on API errors, refusals, truncation or invalid JSON.
  4. Route the model-id prefix in `get_provider` (`app/providers/__init__.py`).
  5. Add the key name to `.env.example` and the prices to `app/pricing.json`.
  6. Run the offline tests, then the run-eval skill for the new model only.
