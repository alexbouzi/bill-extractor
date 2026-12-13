"""OpenAI via the official `openai` SDK (Responses API), with strict JSON-schema structured output."""
import base64
import json
import time

import openai

from app.providers.base import ExtractionError, ExtractionResult, call_timeout
from app.schema import BillFields, json_schema

TIMEOUT_S = 30.0
SDK_RETRIES = 2  # the SDK's own default

# Extraction is simple: lowest reasoning effort the model accepts (reasoning tokens are billed as output).
MODEL_SETTINGS = {
    "gpt-6-luna": {"reasoning": {"effort": "none"}},
    "gpt-6.1-terra": {"reasoning": {"effort": "low"}},
}


class OpenAIProvider:
    def __init__(self, model: str, retries: int | None = None, deadline: float | None = None):
        self.model = model
        self.deadline = deadline
        self.attempts = 1 + (SDK_RETRIES if retries is None else retries)  # the SDK retries by itself
        # Reads OPENAI_API_KEY. The SDK retries 429/5xx/timeouts (twice by default) with backoff by itself.
        self.client = openai.OpenAI(timeout=TIMEOUT_S, max_retries=self.attempts - 1)
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str, schema: type[BillFields] = BillFields) -> ExtractionResult:
        content = [
            {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(img).decode(),
             "detail": "high"}
            for img in images
        ]
        content.append({"type": "input_text", "text": "Extract the fields from this bill."})

        timeout = call_timeout(self.deadline, TIMEOUT_S, self.attempts)  # per attempt; SDK retries share the rest
        start = time.perf_counter()
        try:
            resp = self.client.responses.create(
                model=self.model,
                timeout=timeout,
                instructions=prompt,
                input=[{"role": "user", "content": content}],
                text={"format": {"type": "json_schema", "name": "bill_fields", "schema": json_schema(schema),
                                 "strict": True}},
                max_output_tokens=2048,
                store=False,  # bills hold personal data: do not keep responses on OpenAI's side
                **self.settings,
            )
        except openai.APIConnectionError as e:
            raise ExtractionError(f"Δεν υπάρχει σύνδεση με το API ({type(e).__name__}).") from e
        except openai.RateLimitError as e:
            raise ExtractionError("Όριο κλήσεων API, δοκίμασε ξανά σε λίγο.") from e
        except openai.APIStatusError as e:
            raise ExtractionError(f"Σφάλμα API {e.status_code}.") from e  # no e.message: it may echo the request
        latency_ms = round((time.perf_counter() - start) * 1000)

        if resp.status != "completed":
            reason = getattr(resp.incomplete_details, "reason", None)
            raise ExtractionError(f"Το μοντέλο δεν ολοκλήρωσε (status={resp.status}, {reason})")
        try:
            fields = schema.model_validate(json.loads(resp.output_text))
        except (json.JSONDecodeError, ValueError) as e:
            # Only the error type: a validation message quotes the values (names, addresses).
            raise ExtractionError(f"Μη έγκυρη απάντηση από το μοντέλο ({type(e).__name__}).") from e

        usage = resp.usage
        reasoning = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", 0) or 0
        return ExtractionResult(
            fields=fields,
            model=self.model,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,  # already includes reasoning tokens
            latency_ms=latency_ms,
            extra={"reasoning_tokens": reasoning} if reasoning else {},
            usage_known=getattr(usage, "input_tokens", None) is not None,
        )
