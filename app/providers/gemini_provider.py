"""Gemini via the official `google-genai` SDK, with a response schema."""
import time

from google import genai
from google.genai import errors, types

from app.providers.base import ExtractionError, ExtractionResult
from app.schema import BillFields

# Per-model thinking settings, filled in after checking the model's docs.
MODEL_SETTINGS: dict[str, dict] = {}


class GeminiProvider:
    def __init__(self, model: str):
        self.model = model
        self.client = genai.Client()  # reads GEMINI_API_KEY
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

        start = time.perf_counter()
        try:
            resp = self.client.models.generate_content(
                model=self.model, contents=contents, config=config)
        except errors.APIError as e:
            raise ExtractionError(f"Σφάλμα Gemini API {e.code}: {e.message}") from e
        latency_ms = round((time.perf_counter() - start) * 1000)

        if not isinstance(resp.parsed, BillFields):
            raise ExtractionError(f"Μη έγκυρη απάντηση από το Gemini: {resp.text!r}")
        usage = resp.usage_metadata
        thoughts = usage.thoughts_token_count or 0
        return ExtractionResult(
            fields=resp.parsed,
            model=self.model,
            input_tokens=usage.prompt_token_count or 0,
            output_tokens=(usage.candidates_token_count or 0) + thoughts,  # thinking is billed as output
            latency_ms=latency_ms,
            extra={"thinking_tokens": thoughts},
        )
