"""One extraction, used by both the web app and the benchmark (so we measure the real path).

1. Page 1 only; if a form field is still empty and the PDF has more pages, retry once with all pages.
2. Availability: if the model fails (after its retries), the next model of the fallback chain answers,
   so one model's overload or one provider's outage does not stop the office.
3. Accuracy at low cost: a cheap model answers first; only if its form looks risky (warning on a
   critical field, empty field) the escalation model reads the bill again. See eval/simulate.py.
"""
import os
import time
from pathlib import Path

from app import preprocess, pricing, validate
from app.providers import ExtractionError, get_provider

PROMPT_VERSION = "extract_v3"
PROMPT = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
FAST_FAIL_RETRIES = 1  # when another model is waiting, do not keep the user waiting on retries


def _extract(data: bytes, model: str, max_edge: int, retries: int | None = None) -> tuple[list, dict, list]:
    provider = get_provider(model, retries)
    result = provider.extract(preprocess.to_images(data, max_edge, pages="first"), PROMPT)
    form, warnings = validate.build_form(result.fields)
    calls = [result]

    if validate.missing_fields(form) and preprocess.page_count(data) > 1:
        result = provider.extract(preprocess.to_images(data, max_edge, pages="all"), PROMPT)
        form, warnings = validate.build_form(result.fields)
        calls.append(result)
    return calls, form, warnings


def _first_that_answers(data: bytes, models: list[str], max_edge: int, errors: list[str]):
    for i, model in enumerate(models):
        retries = FAST_FAIL_RETRIES if i < len(models) - 1 else None
        try:
            return (model, *_extract(data, model, max_edge, retries))
        except ExtractionError as e:
            errors.append(f"{model}: {e}")
    raise ExtractionError(" | ".join(errors))


def _as_list(models) -> list[str]:
    if isinstance(models, str):
        models = models.split(",")
    return [m.strip() for m in models or [] if m and m.strip()]


def _total_cost(calls: list) -> dict | None:
    parts = [pricing.cost(c.model, c.input_tokens, c.output_tokens) for c in calls]
    parts = [p for p in parts if p]
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    usd = sum(p["usd"] for p in parts)
    eur = sum(p["eur"] or 0 for p in parts)
    return {"usd": round(usd, 8), "eur": round(eur, 8),
            "calculation": " + ".join(f"({p['calculation']})" for p in parts) + f" = €{eur:.6f}",
            "parts": parts}


# App configuration (.env). Defaults = the recommended setup; an empty value turns a feature off.
DEFAULTS = {
    "EXTRACTOR_MODEL": "gemini-3.5-flash-lite",
    "EXTRACTOR_ESCALATION_MODEL": "gemini-3.8-flash",
    "EXTRACTOR_FALLBACK_MODEL": "gemini-3.8-flash,claude-sonnet-5-5",
    "MAX_IMAGE_EDGE": "1000",
}


def settings() -> dict:
    env = {k: os.environ.get(k, v) for k, v in DEFAULTS.items()}
    return {"model": env["EXTRACTOR_MODEL"], "max_edge": int(env["MAX_IMAGE_EDGE"]),
            "fallback_models": env["EXTRACTOR_FALLBACK_MODEL"],
            "escalation_model": env["EXTRACTOR_ESCALATION_MODEL"] or None}


def run_configured(data: bytes) -> dict:
    """What the web app runs: the configured models and image size."""
    return run(data, **settings())


def run(data: bytes, model: str, max_edge: int = 1000, fallback_models=(), escalation_model: str | None = None) -> dict:
    start = time.perf_counter()
    errors: list[str] = []
    chain = [model] + [m for m in _as_list(fallback_models) if m != model]
    used, calls, form, warnings = _first_that_answers(data, chain, max_edge, errors)

    reasons, escalation_error = [], None
    # Escalate only the primary model's answer: if a fallback answered, the primary provider is struggling,
    # and the fallback models are already the strong ones.
    if escalation_model and used == model and used != escalation_model:
        reasons = validate.needs_escalation(form, warnings)
        if reasons:
            try:
                # The cheap answer is ready: one quick retry, not a long backoff, before falling back to it.
                esc_calls, form, warnings = _extract(data, escalation_model, max_edge, FAST_FAIL_RETRIES)
                calls += esc_calls
                used = escalation_model
            except ExtractionError as e:
                escalation_error = str(e)  # keep the cheap answer; the warnings are still shown

    return {
        "form": form,
        "warnings": warnings,
        "extracted": calls[-1].fields.model_dump(),
        "meta": {
            "model": used,
            "models_called": [c.model for c in calls],
            "errors": errors,  # models that failed before one answered
            "escalated": reasons,  # why the stronger model was asked, empty if not
            "escalation_error": escalation_error,
            "prompt_version": PROMPT_VERSION,
            "max_edge_px": max_edge,
            "calls": len(calls),
            # What the user waits for (image prep, retries, failed models included) vs the successful model calls.
            "response_time_ms": round((time.perf_counter() - start) * 1000),
            "model_time_ms": sum(c.latency_ms for c in calls),
            "input_tokens": sum(c.input_tokens for c in calls),
            "output_tokens": sum(c.output_tokens for c in calls),
            "cost": _total_cost(calls),
            "extra": [c.extra for c in calls if c.extra],
        },
    }
