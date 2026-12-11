from app.providers.base import ExtractionError, ExtractionResult, Provider


def get_provider(model: str, retries: int | None = None) -> Provider:
    """Pick the provider from the model id, so switching model is config, not code.

    retries=None keeps the provider default; fewer retries when another model is waiting as fallback.
    """
    if model.startswith("claude-"):
        from app.providers.claude_provider import ClaudeProvider
        return ClaudeProvider(model, retries)
    if model.startswith("gemini-"):
        from app.providers.gemini_provider import GeminiProvider
        return GeminiProvider(model, retries)
    if model.startswith("gpt-"):
        from app.providers.openai_provider import OpenAIProvider
        return OpenAIProvider(model, retries)
    raise ValueError(f"Unknown model: {model}")


__all__ = ["ExtractionError", "ExtractionResult", "Provider", "get_provider"]
