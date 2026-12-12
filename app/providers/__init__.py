import os

from app.providers.base import ExtractionError, ExtractionResult, Provider

# Env variables that hold each provider's key (the SDKs read them themselves).
KEY_VARS = {
    "claude-": ("ANTHROPIC_API_KEY",),
    "gemini-": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "gpt-": ("OPENAI_API_KEY",),
}


def missing_key(model: str) -> str | None:
    """Name of the env variable a model needs but is not set; None if set (or not a known provider)."""
    for prefix, names in KEY_VARS.items():
        if model.startswith(prefix):
            return None if any(os.environ.get(n) for n in names) else names[0]
    return None


def get_provider(model: str, retries: int | None = None, deadline: float | None = None) -> Provider:
    """Pick the provider from the model id, so switching model is config, not code.

    retries=None keeps the provider default; fewer retries when another model is waiting as fallback.
    deadline: time.monotonic() value by which the whole extraction must finish (None = no limit).
    Any setup problem (no key, SDK error) becomes ExtractionError, so the caller falls back
    to the next model or to manual entry instead of a server error.
    """
    if var := missing_key(model):
        raise ExtractionError(f"Δεν έχει οριστεί το κλειδί {var}.")
    try:
        if model.startswith("claude-"):
            from app.providers.claude_provider import ClaudeProvider
            return ClaudeProvider(model, retries, deadline)
        if model.startswith("gemini-"):
            from app.providers.gemini_provider import GeminiProvider
            return GeminiProvider(model, retries, deadline)
        if model.startswith("gpt-"):
            from app.providers.openai_provider import OpenAIProvider
            return OpenAIProvider(model, retries, deadline)
    except Exception as e:  # noqa: BLE001 - only the type is kept: SDK messages may echo request data
        raise ExtractionError(f"Ο πάροχος δεν ξεκίνησε ({type(e).__name__}).") from e
    raise ValueError(f"Unknown model: {model}")


__all__ = ["ExtractionError", "ExtractionResult", "Provider", "get_provider", "missing_key"]
