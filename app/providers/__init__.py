from app.providers.base import ExtractionError, ExtractionResult, Provider


def get_provider(model: str) -> Provider:
    """Pick the provider from the model id, so switching model is config, not code."""
    if model.startswith("claude-"):
        from app.providers.claude_provider import ClaudeProvider
        return ClaudeProvider(model)
    if model.startswith("gemini-"):
        from app.providers.gemini_provider import GeminiProvider
        return GeminiProvider(model)
    raise ValueError(f"Unknown model: {model}")


__all__ = ["ExtractionError", "ExtractionResult", "Provider", "get_provider"]
