"""Gemini via the official `google-genai` SDK, with a response schema."""
import random
import time

import httpx
from google import genai
from google.genai import errors, types

from app.providers.base import ExtractionError, ExtractionResult, call_timeout, time_left
from app.schema import BillFields

RETRIES = 3
TIMEOUT_S = 30.0
RETRYABLE = (429, 500, 502, 503, 504)  # rate limit, overload, gateway: all temporary (401/403/400 are not)

# Extraction is simple: lowest thinking level the model accepts, to save (billed) thinking tokens.
MODEL_SETTINGS: dict[str, dict] = {
    "gemini-3.8-flash": {"thinking_config": types.ThinkingConfig(thinking_level="LOW")},
    "gemini-3.5-flash-lite": {"thinking_config": types.ThinkingConfig(thinking_level="MINIMAL")},
    "gemini-3.1-flash-lite": {"thinking_config": types.ThinkingConfig(thinking_level="MINIMAL")},
}


def _wait_s(error: Exception, attempt: int) -> float:
    """The server's Retry-After when it sends one, else exponential backoff with jitter (2, 4, 8 s ± 25%)."""
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return 2 ** attempt * 2 * random.uniform(0.75, 1.25)


class GeminiProvider:
    def __init__(self, model: str, retries: int | None = None, deadline: float | None = None):
        self.model = model
        self.retries = RETRIES if retries is None else retries
        self.deadline = deadline
        self.client = genai.Client(http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000)))  # GEMINI_API_KEY
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str, schema: type[BillFields] = BillFields) -> ExtractionResult:
        contents = [types.Part.from_bytes(data=img, mime_type="image/jpeg") for img in images]
        contents.append("Extract the fields from this bill.")

        # Retry overload/rate-limit errors with backoff (the Anthropic SDK does this itself).
        for attempt in range(self.retries + 1):
            timeout_s = call_timeout(self.deadline, TIMEOUT_S, self.retries + 1 - attempt)
            config = types.GenerateContentConfig(
                system_instruction=prompt,
                response_mime_type="application/json",
                response_schema=schema,
                max_output_tokens=1024,
                http_options=types.HttpOptions(timeout=int(timeout_s * 1000)),
                **self.settings,
            )
            start = time.perf_counter()
            try:
                resp = self.client.models.generate_content(model=self.model, contents=contents, config=config)
                break
            except errors.APIError as e:
                error, failure, temporary = e, f"Σφάλμα Gemini API {e.code}.", e.code in RETRYABLE
            except httpx.HTTPError as e:  # timeouts and network errors
                error, failure, temporary = e, f"Το Gemini δεν απάντησε ({type(e).__name__}).", True
            wait = _wait_s(error, attempt)
            # Retry only a temporary error, and only if the wait still leaves time for a real call.
            if not (temporary and attempt < self.retries and wait + 3 < time_left(self.deadline)):
                raise ExtractionError(failure) from error
            time.sleep(wait)
        latency_ms = round((time.perf_counter() - start) * 1000)  # last (successful) attempt only

        if not isinstance(resp.parsed, schema):
            # Never the response text here: it may hold the customer's name and address.
            raise ExtractionError("Μη έγκυρη απάντηση από το Gemini (δεν ταιριάζει στο schema).")
        usage = resp.usage_metadata
        if usage is None:  # the answer is usable, but its cost is not: say so instead of counting 0
            return ExtractionResult(fields=resp.parsed, model=self.model, input_tokens=0, output_tokens=0,
                                    latency_ms=latency_ms, usage_known=False)
        thoughts = usage.thoughts_token_count or 0
        # Implicit caching: part of the input may be billed at the lower cached rate. Recorded so the
        # cost we compute can be checked against the invoice; we price all input at the full rate.
        cached = usage.cached_content_token_count or 0
        return ExtractionResult(
            fields=resp.parsed,
            model=self.model,
            input_tokens=usage.prompt_token_count or 0,
            output_tokens=(usage.candidates_token_count or 0) + thoughts,  # thinking is billed as output
            latency_ms=latency_ms,
            extra={"thinking_tokens": thoughts, **({"cached_input_tokens": cached} if cached else {})},
            usage_known=usage.prompt_token_count is not None,
        )
