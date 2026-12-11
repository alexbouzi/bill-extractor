from dataclasses import dataclass, field
from typing import Protocol

from app.schema import BillFields


class ExtractionError(RuntimeError):
    """The model call failed or returned something unusable."""


@dataclass
class ExtractionResult:
    fields: BillFields
    model: str
    input_tokens: int
    output_tokens: int          # billed output, thinking included
    latency_ms: int             # wall time of the API call only
    extra: dict = field(default_factory=dict)


class Provider(Protocol):
    model: str

    def extract(self, images: list[bytes], prompt: str) -> ExtractionResult: ...
