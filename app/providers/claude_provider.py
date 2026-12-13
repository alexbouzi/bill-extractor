"""Claude via the official `anthropic` SDK, with JSON-schema structured output."""
import base64
import json
import time

import anthropic

from app.providers.base import ExtractionError, ExtractionResult, call_timeout
from app.schema import BillFields, json_schema

TIMEOUT_S = 30.0
SDK_RETRIES = 2  # the SDK's own default

# Extraction is simple: keep thinking off and effort low to save output tokens.
MODEL_SETTINGS = {
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}, "effort": "low"},
    "claude-sonnet-5-5": {"thinking": {"type": "between_tools"}, "effort": "low"},
}

class ClaudeProvider:
    def __init__(self, model: str, retries: int | None = None, deadline: float | None = None):
        self.model = model
        self.deadline = deadline
        self.attempts = 1 + (SDK_RETRIES if retries is None else retries)  # the SDK retries by itself
        # Reads ANTHROPIC_API_KEY. The SDK retries 429/5xx/timeouts (twice by default) with backoff by itself.
        self.client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=self.attempts - 1)
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str, schema: type[BillFields] = BillFields) -> ExtractionResult:
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(img).decode()}}
            for img in images
        ]
        content.append({"type": "text", "text": "Extract the fields from this bill."})

        kwargs = {}
        if "thinking" in self.settings:
            kwargs["thinking"] = self.settings["thinking"]
        output_config = {"format": {"type": "json_schema", "schema": json_schema(schema)}}
        if "effort" in self.settings:
            output_config["effort"] = self.settings["effort"]

        timeout = call_timeout(self.deadline, TIMEOUT_S, self.attempts)  # per attempt; SDK retries share the rest
        start = time.perf_counter()
        try:
            resp = self.client.messages.create(
                model=self.model,
                timeout=timeout,
                max_tokens=1024,
                system=prompt,
                messages=[{"role": "user", "content": content}],
                output_config=output_config,
                **kwargs,
            )
        except anthropic.APIConnectionError as e:
            raise ExtractionError(f"Δεν υπάρχει σύνδεση με το API ({type(e).__name__}).") from e
        except anthropic.RateLimitError as e:
            raise ExtractionError("Όριο κλήσεων API, δοκίμασε ξανά σε λίγο.") from e
        except anthropic.APIStatusError as e:
            raise ExtractionError(f"Σφάλμα API {e.status_code}.") from e  # no e.message: it may echo the request
        latency_ms = round((time.perf_counter() - start) * 1000)

        if resp.stop_reason != "end_turn":
            raise ExtractionError(f"Το μοντέλο σταμάτησε με stop_reason={resp.stop_reason}")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            fields = schema.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValueError) as e:
            # Only the error type: a validation message quotes the values (names, addresses).
            raise ExtractionError(f"Μη έγκυρη απάντηση από το μοντέλο ({type(e).__name__}).") from e

        return ExtractionResult(
            fields=fields,
            model=self.model,
            input_tokens=getattr(resp.usage, "input_tokens", 0) or 0,
            output_tokens=getattr(resp.usage, "output_tokens", 0) or 0,
            latency_ms=latency_ms,
            usage_known=getattr(resp.usage, "input_tokens", None) is not None,
        )
