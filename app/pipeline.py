"""One extraction, used by both the web app and the benchmark (so we measure the real path).

1. Page 1 only; if a form field is still empty, or (prompt v5) the address was not read next to a
   supply label, and the PDF has more pages, retry once with the first pages.
2. Availability: if the model fails (after its retries), the next model of the fallback chain answers,
   so one model's overload or one provider's outage does not stop the office.
3. Accuracy at low cost: a cheap model answers first; only if its form looks risky (warning on a
   critical field, empty field) the escalation model reads the bill again. See eval/simulate.py.
   The two readings are merged on the critical fields: a disagreement is shown, not hidden.
4. One time budget for all of it (DEADLINE_S): no chain of retries and fallbacks can keep the user waiting.
"""
import os
import time
from functools import cache
from pathlib import Path

from app import preprocess, pricing, validate
from app.providers import ExtractionError, get_provider
from app.providers.base import MIN_CALL_S, time_left
from app.schema import schema_for

PROMPT_VERSION = "extract_v5"
FAST_FAIL_RETRIES = 1  # when another model is waiting, do not keep the user waiting on retries
DEADLINE_S = 45.0  # whole extraction; after that the user types the fields by hand


@cache
def load_prompt(version: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{version}.md").read_text(encoding="utf-8")


PROMPT = load_prompt(PROMPT_VERSION)


def _extract(data: bytes, model: str, max_edge: int, retries: int | None, deadline: float | None,
             prompt_version: str, attempts: list) -> tuple[list, dict, list]:
    provider = get_provider(model, retries, deadline=deadline)
    prompt, schema = load_prompt(prompt_version), schema_for(prompt_version)
    result = provider.extract(preprocess.to_images(data, max_edge, pages="first"), prompt, schema)
    form, warnings = validate.build_form(result.fields)
    calls = [result]

    unsure = validate.missing_fields(form) or not validate.supply_label_ok(result.fields)
    if unsure and preprocess.page_count(data) > 1 and time_left(deadline) > MIN_CALL_S:
        start = time.perf_counter()
        try:
            more = provider.extract(preprocess.to_images(data, max_edge, pages="all"), prompt, schema)
            calls.append(more)
            form, warnings = validate.build_form(more.fields)
        except ExtractionError as e:  # keep the page-1 answer and its warnings, but record the failed call
            attempts.append({"model": model, "step": "more_pages", "outcome": "error", "error": str(e),
                             "ms": round((time.perf_counter() - start) * 1000)})
    return calls, form, warnings


def _attempt(attempts: list, model: str, fn):
    """Run one model and record the attempt (model, outcome, time) whether it succeeds or not."""
    start = time.perf_counter()
    try:
        out = fn()
        attempts.append({"model": model, "outcome": "ok", "ms": round((time.perf_counter() - start) * 1000)})
        return out
    except ExtractionError as e:
        attempts.append({"model": model, "outcome": "error", "error": str(e),
                         "ms": round((time.perf_counter() - start) * 1000)})
        raise


def _first_that_answers(data: bytes, models: list[str], max_edge: int, errors: list[str], attempts: list,
                        deadline: float | None, prompt_version: str):
    for i, model in enumerate(models):
        if i and time_left(deadline) < MIN_CALL_S:
            errors.append(f"{model}: δεν έμεινε χρόνος")
            break
        retries = FAST_FAIL_RETRIES if i < len(models) - 1 else None
        try:
            return (model, *_attempt(attempts, model,
                                     lambda: _extract(data, model, max_edge, retries, deadline, prompt_version,
                                                      attempts)))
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


def run(data: bytes, model: str, max_edge: int = 1000, fallback_models=(), escalation_model: str | None = None,
        prompt_version: str = PROMPT_VERSION, deadline_s: float | None = DEADLINE_S) -> dict:
    start = time.perf_counter()
    deadline = time.monotonic() + deadline_s if deadline_s else None
    errors: list[str] = []
    attempts: list[dict] = []
    chain = [model] + [m for m in _as_list(fallback_models) if m != model]
    used, calls, form, warnings = _first_that_answers(data, chain, max_edge, errors, attempts, deadline, prompt_version)

    reasons, escalation_error = [], None
    # Escalate only the primary model's answer: if a fallback answered, the primary provider is struggling,
    # and the fallback models are already the strong ones.
    if escalation_model and used == model and used != escalation_model:
        reasons = validate.needs_escalation(form, warnings)
        if reasons and time_left(deadline) < MIN_CALL_S:
            escalation_error = "δεν έμεινε χρόνος"
        elif reasons:
            try:
                # The cheap answer is ready: one quick retry, not a long backoff, before falling back to it.
                esc_calls, esc_form, esc_warnings = _attempt(attempts, escalation_model, lambda: _extract(
                    data, escalation_model, max_edge, FAST_FAIL_RETRIES, deadline, prompt_version, attempts))
                form, warnings = validate.merge_escalation(form, esc_form, esc_warnings)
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
            "document_type": getattr(calls[-1].fields, "document_type", None),
            "prompt_version": prompt_version,
            "max_edge_px": max_edge,
            "calls": len(calls),
            "attempts": attempts,  # every model tried, failed ones included
            # What the user waits for (image prep, retries, failed models included) vs the successful model calls.
            "response_time_ms": round((time.perf_counter() - start) * 1000),
            "model_time_ms": sum(c.latency_ms for c in calls),
            "input_tokens": sum(c.input_tokens for c in calls),
            "output_tokens": sum(c.output_tokens for c in calls),
            "cost": _total_cost(calls),
            # False when the cost above may be too low: a failed call may still have been billed (e.g. an
            # unusable answer), or a call came without token counts or without a known price.
            "cost_complete": all(a["outcome"] == "ok" for a in attempts) and all(
                c.usage_known and pricing.cost(c.model, c.input_tokens, c.output_tokens) for c in calls),
            "extra": [c.extra for c in calls if c.extra],
        },
    }
