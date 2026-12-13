import time
from dataclasses import dataclass, field
from typing import Protocol

from app.schema import BillFields


class ExtractionError(RuntimeError):
    """The model call failed or returned something unusable.

    The message reaches logs and the page: never put response text or field values in it,
    only codes and short Greek descriptions.
    """


@dataclass
class ExtractionResult:
    fields: BillFields
    model: str
    input_tokens: int
    output_tokens: int          # billed output, thinking included
    latency_ms: int             # wall time of the API call only
    extra: dict = field(default_factory=dict)
    usage_known: bool = True    # False: the API sent no token counts, so the cost of this call is unknown


class Provider(Protocol):
    model: str

    def extract(self, images: list[bytes], prompt: str, schema: type[BillFields] = BillFields) -> ExtractionResult: ...


MIN_CALL_S = 3.0  # no point starting a model call with less time than this left


def call_timeout(deadline: float | None, default_s: float, attempts_left: int = 1) -> float:
    """Timeout for one attempt: the provider's default, but never past the extraction's deadline.

    The time left is shared by the attempts still allowed, so retries cannot overrun it either.
    """
    if deadline is None:
        return default_s
    left = deadline - time.monotonic()
    if left < MIN_CALL_S:
        raise ExtractionError("Δεν έμεινε χρόνος για άλλη προσπάθεια.")
    return min(default_s, left / max(attempts_left, 1))


def time_left(deadline: float | None) -> float:
    return float("inf") if deadline is None else deadline - time.monotonic()
