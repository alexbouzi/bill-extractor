"""OpenAI via the official `openai` SDK (Responses API), with strict JSON-schema structured output."""
import base64
import json
import time

import openai

from app.providers.base import ExtractionError, ExtractionResult
from app.schema import BILL_JSON_SCHEMA, BillFields

TIMEOUT_S = 30.0

# Extraction is simple: lowest reasoning effort the model accepts (reasoning tokens are billed as output).
MODEL_SETTINGS = {
    "gpt-6-luna": {"reasoning": {"effort": "none"}},
    "gpt-6.1-terra": {"reasoning": {"effort": "low"}},
}


class OpenAIProvider:
    def __init__(self, model: str, retries: int | None = None):
        self.model = model
        # Reads OPENAI_API_KEY. The SDK retries 429/5xx/timeouts (twice by default) with backoff by itself.
        self.client = openai.OpenAI(timeout=TIMEOUT_S, **({} if retries is None else {"max_retries": retries}))
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str) -> ExtractionResult:
        content = [
            {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(img).decode(),
             "detail": "high"}
            for img in images
        ]
        content.append({"type": "input_text", "text": "Extract the fields from this bill."})

        start = time.perf_counter()
        try:
            resp = self.client.responses.create(
                model=self.model,
                instructions=prompt,
                input=[{"role": "user", "content": content}],
                text={"format": {"type": "json_schema", "name": "bill_fields", "schema": BILL_JSON_SCHEMA,
                                 "strict": True}},
                max_output_tokens=2048,
                store=False,  # bills hold personal data: do not keep responses on OpenAI's side
                **self.settings,
            )
        except openai.APIConnectionError as e:
            raise ExtractionError(f"Δεν υπάρχει σύνδεση με το API: {e}") from e
        except openai.RateLimitError as e:
            raise ExtractionError("Όριο κλήσεων API, δοκίμασε ξανά σε λίγο.") from e
        except openai.APIStatusError as e:
            raise ExtractionError(f"Σφάλμα API {e.status_code}: {e.message}") from e
        latency_ms = round((time.perf_counter() - start) * 1000)

        if resp.status != "completed":
            reason = getattr(resp.incomplete_details, "reason", None)
            raise ExtractionError(f"Το μοντέλο δεν ολοκλήρωσε (status={resp.status}, {reason})")
        try:
            fields = BillFields.model_validate(json.loads(resp.output_text))
        except (json.JSONDecodeError, ValueError) as e:
            raise ExtractionError(f"Μη έγκυρο JSON από το μοντέλο: {e}") from e

        usage = resp.usage
        reasoning = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", 0) or 0
        return ExtractionResult(
            fields=fields,
            model=self.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,  # already includes reasoning tokens
            latency_ms=latency_ms,
            extra={"reasoning_tokens": reasoning} if reasoning else {},
        )
