"""Provider adapters (app/providers/) with the vendor SDK replaced by a fake: parsing, retries, usage."""
import json
from types import SimpleNamespace

import pytest
from google.genai import errors

from app.providers import ExtractionError, get_provider
from tests.fakes import NRG


def test_openai_provider_parses_structured_output(monkeypatch):
    from app.providers import openai_provider

    sent = {}

    class FakeResponses:
        def create(self, **kwargs):
            sent.update(kwargs)
            usage = SimpleNamespace(input_tokens=1500, output_tokens=120,
                                    output_tokens_details=SimpleNamespace(reasoning_tokens=20))
            return SimpleNamespace(status="completed", incomplete_details=None, usage=usage,
                                   output_text=json.dumps(NRG.model_dump(), ensure_ascii=False))

    monkeypatch.setattr(openai_provider.openai, "OpenAI", lambda **kw: SimpleNamespace(responses=FakeResponses()))
    p = get_provider("gpt-6-luna")
    assert isinstance(p, openai_provider.OpenAIProvider)
    r = p.extract([b"jpeg"], "prompt")
    assert r.fields == NRG
    assert (r.input_tokens, r.output_tokens) == (1500, 120)  # output already includes reasoning
    assert r.extra == {"reasoning_tokens": 20}
    assert sent["store"] is False and sent["text"]["format"]["strict"] is True


def fake_gemini(monkeypatch, outcomes):
    """Gemini SDK stand-in: each call pops the next outcome (an exception to raise or a response)."""
    from app.providers import gemini_provider

    calls = []

    def generate_content(**kw):
        calls.append(kw["model"])
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    monkeypatch.setattr(gemini_provider.genai, "Client", lambda **kw: client)
    monkeypatch.setattr(gemini_provider.time, "sleep", lambda s: None)
    return calls


def gemini_ok(cached=0):
    usage = SimpleNamespace(prompt_token_count=1600, candidates_token_count=150, thoughts_token_count=10,
                            cached_content_token_count=cached)
    return SimpleNamespace(parsed=NRG, text="", usage_metadata=usage)


@pytest.mark.parametrize("code", [502, 504])
def test_gemini_retries_gateway_errors(monkeypatch, code):
    calls = fake_gemini(monkeypatch, [errors.APIError(code, {"error": {"message": "gateway"}}), gemini_ok()])
    r = get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert len(calls) == 2 and r.fields == NRG


def test_gemini_does_not_retry_a_bad_request(monkeypatch):
    calls = fake_gemini(monkeypatch, [errors.APIError(400, {"error": {"message": "bad"}}), gemini_ok()])
    with pytest.raises(ExtractionError):
        get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert len(calls) == 1


def test_gemini_reports_thinking_and_cached_tokens(monkeypatch):
    fake_gemini(monkeypatch, [gemini_ok(cached=800)])
    r = get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert (r.input_tokens, r.output_tokens) == (1600, 160)  # thinking is billed as output
    assert r.extra == {"thinking_tokens": 10, "cached_input_tokens": 800}
