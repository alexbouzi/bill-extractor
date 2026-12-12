"""One extraction (app/pipeline.py): all-pages retry, fallback chain, cheap-then-escalate, timing, settings."""
import pytest

from app import pipeline
from tests.fakes import CLEAN, NRG, Down, Fixed, make_pdf


def test_all_pages_retry_when_a_field_is_missing(monkeypatch):
    p = Fixed("cheap", CLEAN.model_copy(update={"supply_number": ""}))
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None: p)
    pipeline.run(make_pdf(5), "cheap", 300)
    assert p.images_seen == [1, 3]  # page 1, then at most MAX_PAGES


def test_fallback_model_answers_when_primary_fails(monkeypatch):
    seen = []

    def provider(m, retries=None):
        seen.append((m, retries))
        return Fixed("third", NRG) if m == "third" else Down(m)

    monkeypatch.setattr(pipeline, "get_provider", provider)
    r = pipeline.run(make_pdf(), "primary", 800, fallback_models="second, third")
    assert r["meta"]["model"] == "third"
    assert len(r["meta"]["errors"]) == 2
    assert r["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    # models with a fallback behind them retry once; the last one keeps its default retries
    assert seen == [("primary", 1), ("second", 1), ("third", None)]


@pytest.mark.parametrize("cheap,escalates", [(CLEAN, False), (NRG, True)])
def test_escalation_only_when_cheap_answer_is_risky(monkeypatch, cheap, escalates):
    strong = CLEAN.model_copy(update={"full_name": "STRONG"})
    seen = []

    def provider(m, retries=None):
        seen.append((m, retries))
        return Fixed(m, cheap if m == "cheap" else strong)

    monkeypatch.setattr(pipeline, "get_provider", provider)
    r = pipeline.run(make_pdf(), "cheap", 800, escalation_model="strong")
    assert bool(r["meta"]["escalated"]) is escalates
    assert r["meta"]["model"] == ("strong" if escalates else "cheap")
    assert r["meta"]["models_called"] == (["cheap", "strong"] if escalates else ["cheap"])
    if escalates:  # the cheap answer is ready: the strong model gets one quick retry, not a long backoff
        assert ("strong", pipeline.FAST_FAIL_RETRIES) in seen


def test_no_escalation_after_a_fallback_answered(monkeypatch):
    seen = []

    def provider(m, retries=None):
        seen.append(m)
        return Down(m) if m == "cheap" else Fixed(m, NRG)  # NRG would normally escalate

    monkeypatch.setattr(pipeline, "get_provider", provider)
    r = pipeline.run(make_pdf(), "cheap", 800, fallback_models="backup", escalation_model="strong")
    assert r["meta"]["model"] == "backup"
    assert "strong" not in seen and r["meta"]["escalated"] == []


def test_response_time_includes_everything_model_time_only_calls(monkeypatch):
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None: Fixed(m, CLEAN))
    m = pipeline.run(make_pdf(), "cheap", 800)["meta"]
    assert m["model_time_ms"] == 5
    assert m["response_time_ms"] >= 0 and "latency_ms" not in m


def test_settings_follow_env_and_empty_value_turns_feature_off(monkeypatch):
    monkeypatch.setenv("EXTRACTOR_MODEL", "cheap")
    monkeypatch.setenv("EXTRACTOR_ESCALATION_MODEL", "")
    monkeypatch.delenv("MAX_IMAGE_EDGE", raising=False)
    s = pipeline.settings()
    assert s["model"] == "cheap" and s["escalation_model"] is None and s["max_edge"] == 1000
