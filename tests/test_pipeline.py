"""One extraction (app/pipeline.py): all-pages retry, fallback chain, cheap-then-escalate, timing, settings."""
import pytest

from app import pipeline
from tests.fakes import CLEAN, NRG, Down, Fixed, make_pdf


def test_all_pages_retry_when_a_field_is_missing(monkeypatch):
    p = Fixed("cheap", CLEAN.model_copy(update={"supply_number": ""}))
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: p)
    pipeline.run(make_pdf(5), "cheap", 300)
    assert p.images_seen == [1, 3]  # page 1, then at most MAX_PAGES


def test_fallback_model_answers_when_primary_fails(monkeypatch):
    seen = []

    def provider(m, retries=None, **kw):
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

    def provider(m, retries=None, **kw):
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

    def provider(m, retries=None, **kw):
        seen.append(m)
        return Down(m) if m == "cheap" else Fixed(m, NRG)  # NRG would normally escalate

    monkeypatch.setattr(pipeline, "get_provider", provider)
    r = pipeline.run(make_pdf(), "cheap", 800, fallback_models="backup", escalation_model="strong")
    assert r["meta"]["model"] == "backup"
    assert "strong" not in seen and r["meta"]["escalated"] == []


def test_response_time_includes_everything_model_time_only_calls(monkeypatch):
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: Fixed(m, CLEAN))
    m = pipeline.run(make_pdf(), "cheap", 800)["meta"]
    assert m["model_time_ms"] == 5
    assert m["response_time_ms"] >= 0 and "latency_ms" not in m


def test_settings_follow_env_and_empty_value_turns_feature_off(monkeypatch):
    monkeypatch.setenv("EXTRACTOR_MODEL", "cheap")
    monkeypatch.setenv("EXTRACTOR_ESCALATION_MODEL", "")
    monkeypatch.delenv("MAX_IMAGE_EDGE", raising=False)
    s = pipeline.settings()
    assert s["model"] == "cheap" and s["escalation_model"] is None and s["max_edge"] == 1000


def test_deadline_stops_the_fallback_chain(monkeypatch):
    seen = []

    def provider(m, retries=None, **kw):
        seen.append(m)
        return Down(m)

    monkeypatch.setattr(pipeline, "get_provider", provider)
    monkeypatch.setattr(pipeline, "time_left", lambda deadline: 1.0)  # as if the 45 s were almost used up
    with pytest.raises(pipeline.ExtractionError, match="χρόνος"):
        pipeline.run(make_pdf(), "primary", 800, fallback_models="second,third")
    assert seen == ["primary"]


def test_failed_attempts_are_recorded_and_cost_marked_incomplete(monkeypatch):
    monkeypatch.setattr(pipeline, "get_provider",
                        lambda m, retries=None, **kw: Down(m) if m == "primary" else Fixed(m, CLEAN))
    m = pipeline.run(make_pdf(), "primary", 800, fallback_models="backup")["meta"]
    assert [(a["model"], a["outcome"]) for a in m["attempts"]] == [("primary", "error"), ("backup", "ok")]
    assert m["cost_complete"] is False


def test_escalation_that_finds_nothing_keeps_it_empty_and_shows_the_first_reading(monkeypatch):
    # e.g. a gas bill: the strong model rightly finds no electricity supply number, the cheap one invented one
    strong = NRG.model_copy(update={"supply_number": ""})
    monkeypatch.setattr(pipeline, "get_provider",
                        lambda m, retries=None, **kw: Fixed(m, NRG if m == "cheap" else strong))
    r = pipeline.run(make_pdf(), "cheap", 800, escalation_model="strong")
    assert r["form"]["supply_number"] == ""
    assert any(w["field"] == "supply_number" and "07214837" in w["message"] for w in r["warnings"])


def test_escalation_that_disagrees_shows_the_other_reading(monkeypatch):
    cheap = NRG.model_copy(update={"supply_street": "ΣΜΥΡΝΗΣ 14"})  # the sideways-photo mistake
    monkeypatch.setattr(pipeline, "get_provider",
                        lambda m, retries=None, **kw: Fixed(m, cheap if m == "cheap" else NRG))
    r = pipeline.run(make_pdf(), "cheap", 800, escalation_model="strong")
    assert r["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    assert any(w["field"] == "street" and "ΣΜΥΡΝΗΣ 14" in w["message"] for w in r["warnings"])


def test_address_without_a_supply_label_reads_the_next_pages(monkeypatch):
    from app.schema import BillFieldsV5
    mailing_only = BillFieldsV5(**CLEAN.model_dump(), document_type="electricity",
                                supply_address_label="Στοιχεία αποστολής")
    p = Fixed("cheap", mailing_only)
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: p)
    r = pipeline.run(make_pdf(3), "cheap", 300, prompt_version="extract_v5")
    assert p.images_seen == [1, 3]
    assert any(w["field"] == "street" and "παροχής" in w["message"] for w in r["warnings"])


def test_nrg_supply_address_on_page_two_replaces_the_mailing_address_of_page_one(monkeypatch):
    """Page 1 shows only the mailing address (ΣΜΥΡΝΗΣ 14); page 2 has the supply address (ΣΜΥΡΝΗΣ 22)."""
    from app.schema import BillFieldsV5
    page1 = BillFieldsV5(**NRG.model_dump() | {"supply_street": "ΣΜΥΡΝΗΣ 14"}, document_type="electricity",
                         supply_address_label="Στοιχεία αποστολής")
    pages = BillFieldsV5(**NRG.model_dump(), document_type="electricity", supply_address_label="Δ/νση Μετρητή")

    class TwoPages(Fixed):
        def extract(self, images, prompt, schema=None):
            self.fields = page1 if len(images) == 1 else pages
            return super().extract(images, prompt, schema)
    p = TwoPages("cheap", page1)
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: p)
    r = pipeline.run(make_pdf(2), "cheap", 300, prompt_version="extract_v5")
    assert p.images_seen == [1, 2]
    assert r["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    assert not any("Στοιχεία αποστολής" in w["message"] for w in r["warnings"])


def test_failed_next_pages_read_keeps_page_one_and_is_recorded(monkeypatch):
    from app.providers import ExtractionError

    class PageOneOnly(Fixed):
        def extract(self, images, prompt, schema=None):
            if len(images) > 1:
                raise ExtractionError("503")
            return super().extract(images, prompt, schema)
    p = PageOneOnly("gemini-3.5-flash-lite", CLEAN.model_copy(update={"supply_number": ""}))
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: p)
    r = pipeline.run(make_pdf(3), "gemini-3.5-flash-lite", 300)
    assert r["form"]["full_name"] == CLEAN.full_name  # the page-1 answer is still shown
    assert [(a.get("step"), a["outcome"]) for a in r["meta"]["attempts"]] == [("more_pages", "error"), (None, "ok")]
    assert r["meta"]["cost_complete"] is False  # the failed call may have been billed


def test_cost_is_complete_only_when_every_call_has_usage_and_a_price(monkeypatch):
    p = Fixed("gemini-3.5-flash-lite", CLEAN)
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: p)
    assert pipeline.run(make_pdf(), "gemini-3.5-flash-lite", 300)["meta"]["cost_complete"] is True
    unpriced = Fixed("model-without-price", CLEAN)
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: unpriced)
    assert pipeline.run(make_pdf(), "model-without-price", 300)["meta"]["cost_complete"] is False
