"""Provider adapters (app/providers/) with the vendor SDK replaced by a fake: parsing, retries, keys, time, privacy."""
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors

from app import pipeline
from app.providers import ExtractionError, get_provider
from tests.fakes import NRG, make_pdf

PERSONAL = ("ΚΑΡΑΓΙΑΝΝΗ", "ΣΜΥΡΝΗΣ")  # values that must never leak into errors, logs or responses


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    """Tests never depend on the developer's .env: a fake key per provider, removed where a test needs."""
    for var in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(var, "test-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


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


def test_claude_invalid_answer_error_does_not_quote_the_values(monkeypatch):
    from app.providers import claude_provider

    half = {"full_name": "ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", "supply_street": "ΣΜΥΡΝΗΣ 22"}  # fields missing: fails validation

    class FakeMessages:
        def create(self, **kw):
            return SimpleNamespace(stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1),
                                   content=[SimpleNamespace(type="text", text=json.dumps(half, ensure_ascii=False))])

    monkeypatch.setattr(claude_provider.anthropic, "Anthropic", lambda **kw: SimpleNamespace(messages=FakeMessages()))
    with pytest.raises(ExtractionError) as e:
        get_provider("claude-haiku-5-5").extract([b"jpeg"], "prompt")
    assert not any(p in str(e.value) for p in PERSONAL)


def test_missing_key_is_an_extraction_error_not_a_crash(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ExtractionError, match="ANTHROPIC_API_KEY"):
        get_provider("claude-sonnet-5-5")


def fake_gemini(monkeypatch, outcomes):
    """Gemini SDK stand-in: each call pops the next outcome (an exception to raise or a response).

    Returns (models called, sleeps): sleeps are recorded, not slept.
    """
    from app.providers import gemini_provider

    calls, sleeps = [], []

    def generate_content(**kw):
        calls.append(kw["model"])
        out = outcomes.pop(0) if outcomes else errors.APIError(503, {"error": {"message": "down"}})
        if isinstance(out, Exception):
            raise out
        return out

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    monkeypatch.setattr(gemini_provider.genai, "Client", lambda **kw: client)
    monkeypatch.setattr(gemini_provider.time, "sleep", sleeps.append)
    return calls, sleeps


def gemini_ok(cached=0, parsed=NRG, text=""):
    usage = SimpleNamespace(prompt_token_count=1600, candidates_token_count=150, thoughts_token_count=10,
                            cached_content_token_count=cached)
    return SimpleNamespace(parsed=parsed, text=text, usage_metadata=usage)


@pytest.mark.parametrize("code", [502, 503, 504])
def test_gemini_retries_temporary_errors(monkeypatch, code):
    calls, _ = fake_gemini(monkeypatch, [errors.APIError(code, {"error": {"message": "gateway"}}), gemini_ok()])
    r = get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert len(calls) == 2 and r.fields == NRG


def test_gemini_retries_a_timeout(monkeypatch):
    calls, _ = fake_gemini(monkeypatch, [httpx.ReadTimeout("slow"), gemini_ok()])
    assert get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt").fields == NRG
    assert len(calls) == 2


def test_gemini_429_waits_as_long_as_retry_after_says(monkeypatch):
    rate = errors.APIError(429, {"error": {"message": "slow down"}},
                           SimpleNamespace(headers={"retry-after": "7"}))
    _, sleeps = fake_gemini(monkeypatch, [rate, gemini_ok()])
    get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert sleeps == [7.0]


@pytest.mark.parametrize("code", [400, 401, 403])
def test_gemini_does_not_retry_errors_that_will_not_go_away(monkeypatch, code):
    calls, _ = fake_gemini(monkeypatch, [errors.APIError(code, {"error": {"message": "no"}}), gemini_ok()])
    with pytest.raises(ExtractionError):
        get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert len(calls) == 1


def test_gemini_stops_retrying_when_the_deadline_is_near(monkeypatch):
    calls, _ = fake_gemini(monkeypatch, [errors.APIError(503, {"error": {"message": "busy"}}), gemini_ok()])
    with pytest.raises(ExtractionError):
        get_provider("gemini-3.5-flash-lite", deadline=time.monotonic() + 4).extract([b"jpeg"], "prompt")
    assert len(calls) == 1  # waiting 2+ s and calling again would overrun the 4 s left


def test_gemini_invalid_answer_error_does_not_quote_the_response(monkeypatch):
    fake_gemini(monkeypatch, [gemini_ok(parsed=None, text='{"full_name": "ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", "x": "ΣΜΥΡΝΗΣ 22"')])
    with pytest.raises(ExtractionError) as e:
        get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert not any(p in str(e.value) for p in PERSONAL)


def test_gemini_reports_thinking_and_cached_tokens(monkeypatch):
    fake_gemini(monkeypatch, [gemini_ok(cached=800)])
    r = get_provider("gemini-3.5-flash-lite").extract([b"jpeg"], "prompt")
    assert (r.input_tokens, r.output_tokens) == (1600, 160)  # thinking is billed as output
    assert r.extra == {"thinking_tokens": 10, "cached_input_tokens": 800}


def test_only_a_gemini_key_and_gemini_down_gives_manual_entry_not_500(client, monkeypatch, caplog):
    """README setup: one Gemini key. The default fallback includes Claude, which has no key: skip it."""
    monkeypatch.setattr(pipeline, "get_provider", get_provider)  # the real one, over the fake SDK below
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("EXTRACTOR_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("EXTRACTOR_FALLBACK_MODEL", "gemini-3.8-flash,claude-sonnet-5-5")
    fake_gemini(monkeypatch, [])  # every call: 503
    r = client.post("/api/extract", files={"file": ("b.pdf", make_pdf(), "application/pdf")})
    assert r.status_code == 502 and "με το χέρι" in r.json()["detail"]
    assert any("ANTHROPIC_API_KEY" in rec.getMessage() for rec in caplog.records)


def test_personal_data_in_a_bad_answer_reaches_no_response_log_or_database(client, monkeypatch, caplog, tmp_path):
    caplog.set_level("INFO")
    monkeypatch.setattr(pipeline, "get_provider", get_provider)
    monkeypatch.setenv("EXTRACTOR_MODEL", "gemini-3.5-flash-lite")
    bad = gemini_ok(parsed=None, text='{"full_name": "ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", "supply_street": "ΣΜΥΡΝΗΣ 22"')
    fake_gemini(monkeypatch, [bad] * 10)
    r = client.post("/api/extract", files={"file": ("b.pdf", make_pdf(), "application/pdf")})
    assert r.status_code == 502
    seen = r.text + "\n".join(rec.getMessage() for rec in caplog.records)
    db = tmp_path / "t.db"
    if db.exists():
        seen += db.read_bytes().decode("utf-8", "ignore")
    assert not any(p in seen for p in PERSONAL)


def test_gemini_without_usage_counts_marks_the_cost_unknown(monkeypatch):
    from types import SimpleNamespace as NS
    from app import pipeline
    fake_gemini(monkeypatch, [NS(parsed=NRG, text="", usage_metadata=None)])
    r = pipeline.run(make_pdf(), "gemini-3.5-flash-lite", 300, prompt_version="extract_v3")
    assert r["meta"]["input_tokens"] == 0 and r["meta"]["cost_complete"] is False
