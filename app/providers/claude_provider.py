"""Claude via the official `anthropic` SDK, with JSON-schema structured output."""
import base64
import json
import time

import anthropic

from app.providers.base import ExtractionError, ExtractionResult
from app.schema import BillFields

TIMEOUT_S = 30.0

# Extraction is simple: keep thinking off and effort low to save output tokens.
MODEL_SETTINGS = {
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}, "effort": "low"},
    "claude-sonnet-5-5": {"thinking": {"type": "between_tools"}, "effort": "low"},
}

SCHEMA = {
    "type": "object",
    "properties": {name: {"type": "string"} for name in BillFields.model_fields},
    "required": list(BillFields.model_fields),
    "additionalProperties": False,
}


class ClaudeProvider:
    def __init__(self, model: str, retries: int | None = None):
        self.model = model
        # Reads ANTHROPIC_API_KEY. The SDK retries 429/5xx/timeouts (twice by default) with backoff by itself.
        self.client = anthropic.Anthropic(timeout=TIMEOUT_S, **({} if retries is None else {"max_retries": retries}))
        self.settings = MODEL_SETTINGS.get(model, {})

    def extract(self, images: list[bytes], prompt: str) -> ExtractionResult:
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(img).decode()}}
            for img in images
        ]
        content.append({"type": "text", "text": "Extract the fields from this bill."})

        kwargs = {}
        if "thinking" in self.settings:
            kwargs["thinking"] = self.settings["thinking"]
        output_config = {"format": {"type": "json_schema", "schema": SCHEMA}}
        if "effort" in self.settings:
            output_config["effort"] = self.settings["effort"]

        start = time.perf_counter()
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=1024,
                system=prompt,
                messages=[{"role": "user", "content": content}],
                output_config=output_config,
                **kwargs,
            )
        except anthropic.APIConnectionError as e:
            raise ExtractionError(f"Δεν υπάρχει σύνδεση με το API: {e}") from e
        except anthropic.RateLimitError as e:
            raise ExtractionError("Όριο κλήσεων API, δοκίμασε ξανά σε λίγο.") from e
        except anthropic.APIStatusError as e:
            raise ExtractionError(f"Σφάλμα API {e.status_code}: {e.message}") from e
        latency_ms = round((time.perf_counter() - start) * 1000)

        if resp.stop_reason != "end_turn":
            raise ExtractionError(f"Το μοντέλο σταμάτησε με stop_reason={resp.stop_reason}")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            fields = BillFields.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValueError) as e:
            raise ExtractionError(f"Μη έγκυρο JSON από το μοντέλο: {e}") from e

        return ExtractionResult(
            fields=fields,
            model=self.model,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            latency_ms=latency_ms,
        )
