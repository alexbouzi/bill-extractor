"""Gemini via the official `google-genai` SDK, with a response schema."""
import time

import httpx
from google import genai
from google.genai import errors, types

from app.providers.base import ExtractionError, ExtractionResult
from app.schema import BillFields

RETRIES = 3
TIMEOUT_MS = 30_000
RETRYABLE = (429, 500, 502, 503, 504)  # rate limit, overload, gateway: all temporary

# Extraction is simple: lowest thinking level the model accepts, to save (billed) thinking tokens.
MODEL_SETTINGS: dict[str, dict] = {
    "gemini-3.8-flash": {"thinking_config": types.ThinkingConfig(thinking_level="LOW")},
    "gemini-3.5-flash-lite": {"thinking_config": types.ThinkingConfig(thinking_level="MINIMAL")},
    "gemini-3.1-flash-lite": {"thinking_config": types.ThinkingConfig(thinking_level="MINIMAL")},
}


class GeminiProvider:
    def __init__(self, model: str, retries: int | None = None):
        self.model = model
        self.retries = RETRIES if retries is None else retries
        self.client = genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_MS))  # reads GEMINI_API_KEY
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str) -> ExtractionResult:
        contents = [types.Part.from_bytes(data=img, mime_type="image/jpeg") for img in images]
        contents.append("Extract the fields from this bill.")
        config = types.GenerateContentConfig(
            system_instruction=prompt,
            response_mime_type="application/json",
            response_schema=BillFields,
            max_output_tokens=1024,
            **self.settings,
        )

        # Retry overload/rate-limit errors with backoff (the Anthropic SDK does this itself).
        for attempt in range(self.retries + 1):
            start = time.perf_counter()
            try:
                resp = self.client.models.generate_content(
                    model=self.model, contents=contents, config=config)
                break
            except errors.APIError as e:
                if e.code in RETRYABLE and attempt < self.retries:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise ExtractionError(f"Σφάλμα Gemini API {e.code}: {e.message}") from e
            except httpx.HTTPError as e:  # timeouts and network errors
                if attempt < self.retries:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise ExtractionError(f"Το Gemini δεν απάντησε: {type(e).__name__}") from e
        latency_ms = round((time.perf_counter() - start) * 1000)  # last (successful) attempt only

        if not isinstance(resp.parsed, BillFields):
            raise ExtractionError(f"Μη έγκυρη απάντηση από το Gemini: {resp.text!r}")
        usage = resp.usage_metadata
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
        )
