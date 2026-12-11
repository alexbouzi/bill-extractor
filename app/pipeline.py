"""One extraction, used by both the web app and the benchmark (so we measure the real path).

Page 1 only; if a form field is still empty and the PDF has more pages, retry once with all pages.
"""
from pathlib import Path

from app import preprocess, pricing, validate
from app.providers import get_provider

PROMPT_VERSION = "extract_v1"
PROMPT = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")


def run(data: bytes, model: str, max_edge: int = 1568) -> dict:
    provider = get_provider(model)
    result = provider.extract(preprocess.to_images(data, max_edge, pages="first"), PROMPT)
    form, warnings = validate.build_form(result.fields)
    calls = [result]

    if validate.missing_fields(form) and preprocess.page_count(data) > 1:
        result = provider.extract(preprocess.to_images(data, max_edge, pages="all"), PROMPT)
        form, warnings = validate.build_form(result.fields)
        calls.append(result)

    input_tokens = sum(c.input_tokens for c in calls)
    output_tokens = sum(c.output_tokens for c in calls)
    return {
        "form": form,
        "warnings": warnings,
        "extracted": result.fields.model_dump(),
        "meta": {
            "model": model,
            "prompt_version": PROMPT_VERSION,
            "max_edge_px": max_edge,
            "calls": len(calls),
            "latency_ms": sum(c.latency_ms for c in calls),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost": pricing.cost(model, input_tokens, output_tokens),
            "extra": [c.extra for c in calls if c.extra],
        },
    }
