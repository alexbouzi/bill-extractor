"""Offline tests: no API calls (the provider is replaced by a fake)."""
import io

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import pipeline, preprocess
from app.providers.base import ExtractionResult
from app.schema import BillFields
from app.validate import build_form, format_supply_number



def make_pdf(pages: int = 1) -> bytes:
    """A small A4 PDF built in memory, so tests never need the (non-public) sample bills."""
    doc = fitz.open()
    for i in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"Test bill page {i + 1}")
    return doc.tobytes()


NRG = BillFields(
    full_name="ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", supply_street="ΣΜΥΡΝΗΣ 22", supply_postal_code="13561",
    supply_city="", supply_area="ΑΓ.ΑΝΑΡΓΥΡΟΙ", mailing_street="ΣΜΥΡΝΗΣ 14", mailing_postal_code="13561",
    mailing_city="ΑΓ.ΑΝΑΡΓΥΡΟΙ", supply_number="1-07214837-09")


# --- validate ---------------------------------------------------------------
@pytest.mark.parametrize("raw,expected,has_warning", [
    ("1 00527419-03 6", "1 00527419-03 6", False),
    ("221849307-02 5", "2 21849307-02 5", False),
    ("1-07214837-09", "1 07214837-09", True),   # check digit not printed
    ("", "", True),
    ("12345", "12345", True),
])
def test_supply_number(raw, expected, has_warning):
    value, warning = format_supply_number(raw)
    assert value == expected
    assert (warning is not None) == has_warning


def test_supply_address_wins_and_difference_is_flagged():
    form, warnings = build_form(NRG)
    assert form["street"] == "ΣΜΥΡΝΗΣ 22"
    assert any(w["field"] == "street" for w in warnings)


def test_mailing_used_when_supply_missing():
    f = NRG.model_copy(update={"supply_street": "", "supply_area": "", "supply_postal_code": ""})
    form, warnings = build_form(f)
    assert form["street"] == "ΣΜΥΡΝΗΣ 14"
    assert any("Δεν βρέθηκε διεύθυνση παροχής" in w["message"] for w in warnings)


@pytest.mark.parametrize("city,area,expected", [
    ("ΘΕΣΣΑΛΟΝΙΚΗ", "ΚΑΛΑΜΑΡΙΑ", "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"),
    ("", "ΑΘΗΝΑ", "ΑΘΗΝΑ"),
    ("ΑΘΗΝΑ", "Αθήνα", "ΑΘΗΝΑ"),   # same place, different spelling: no duplicate
    ("ΘΕΣΣΑΛΟΝΙΚΗ", "ΘΕΣΣΑΛΟΝΙΚΗΣ", "ΘΕΣΣΑΛΟΝΙΚΗ"),  # genitive
])
def test_city_area(city, area, expected):
    from app.validate import format_city
    assert format_city(city, area) == expected


def test_city_area_matches_mailing_without_warning():
    f = NRG.model_copy(update={"supply_city": "ΘΕΣΣΑΛΟΝΙΚΗ", "supply_area": "ΚΑΛΑΜΑΡΙΑ", "mailing_city": "ΚΑΛΑΜΑΡΙΑ"})
    form, warnings = build_form(f)
    assert form["city"] == "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"
    assert not any(w["field"] == "city" for w in warnings)


# --- preprocess -------------------------------------------------------------
def test_pdf_first_page_is_shrunk():
    imgs = preprocess.to_images(make_pdf(), max_edge=1000)
    assert len(imgs) == 1
    assert max(Image.open(io.BytesIO(imgs[0])).size) <= 1000


def test_small_image_is_not_enlarged():
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buf, "PNG")
    img = Image.open(io.BytesIO(preprocess.to_images(buf.getvalue(), max_edge=1568)[0]))
    assert img.size == (400, 300)


def test_unsupported_file_rejected():
    with pytest.raises(preprocess.UnsupportedFile):
        preprocess.sniff(b"GIF89a....")


# --- API with a fake provider ----------------------------------------------
class FakeProvider:
    model = "fake"
    calls = 0

    def extract(self, images, prompt):
        FakeProvider.calls += 1
        return ExtractionResult(fields=NRG, model="fake", input_tokens=1000, output_tokens=100, latency_ms=5)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "get_provider", lambda model, retries=None: FakeProvider())
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    for var in ("EXTRACTOR_ESCALATION_MODEL", "EXTRACTOR_FALLBACK_MODEL"):  # tests must not depend on a local .env
        monkeypatch.setenv(var, "")
    from app.main import app
    return TestClient(app)


def test_extract_and_submit(client):
    pdf = make_pdf(2)
    r = client.post("/api/extract", files={"file": ("b.pdf", pdf, "application/pdf")})
    assert r.status_code == 200
    data = r.json()
    assert data["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    assert data["meta"]["calls"] == 1

    form = dict(data["form"], supply_number="1 07214837-09 4")
    r = client.post("/api/submit", json={"form": form, "extracted_form": data["form"], "meta": data["meta"]})
    assert r.status_code == 200
    assert r.json()["corrected_fields"] == ["supply_number"]


def test_submit_rejects_bad_postal_code(client):
    form = {"full_name": "Α", "street": "Β 1", "postal_code": "123", "city": "Γ", "supply_number": "1"}
    r = client.post("/api/submit", json={"form": form, "extracted_form": form})
    assert r.status_code == 422


def test_unsupported_upload(client):
    r = client.post("/api/extract", files={"file": ("x.gif", b"GIF89a", "image/gif")})
    assert r.status_code == 415


def test_fallback_model_answers_when_primary_fails(monkeypatch):
    from app.providers import ExtractionError

    class Down:
        model = "down"

        def extract(self, images, prompt):
            raise ExtractionError("503")

    seen = []

    def provider(m, retries=None):
        seen.append((m, retries))
        return FakeProvider() if m == "third" else Down()

    monkeypatch.setattr(pipeline, "get_provider", provider)
    r = pipeline.run(make_pdf(), "primary", 800, fallback_models="second, third")
    assert r["meta"]["model"] == "third"
    assert len(r["meta"]["errors"]) == 2
    assert r["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    # models with a fallback behind them retry once; the last one keeps its default retries
    assert seen == [("primary", 1), ("second", 1), ("third", None)]


def test_same_address_two_place_names_are_combined():
    f = NRG.model_copy(update={"supply_street": "ΜΑΚΕΔΟΝΙΑΣ 41", "mailing_street": "ΜΑΚΕΔΟΝΙΑΣ 41",
                               "supply_postal_code": "55134", "mailing_postal_code": "55134",
                               "supply_city": "", "supply_area": "ΘΕΣΣΑΛΟΝΙΚΗ", "mailing_city": "ΚΑΛΑΜΑΡΙΑ"})
    form, warnings = build_form(f)
    assert form["city"] == "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"
    assert not any(w["field"] == "city" for w in warnings)


def test_abbreviation_is_not_duplicated():
    from app.validate import format_city
    assert format_city("ΑΓΙΟΙ ΑΝΑΡΓΥΡΟΙ", "ΑΓ.ΑΝΑΡΓΥΡΟΙ") == "ΑΓΙΟΙ ΑΝΑΡΓΥΡΟΙ"


def test_phone_photo_variants_are_valid_images():
    from eval.make_variants import VARIANTS, page_image
    img = page_image(make_pdf(), edge=600)
    for name, fn in VARIANTS.items():
        out = fn(img)
        assert out.mode == "RGB" and min(out.size) > 300, name


def test_launcher_finds_free_port_and_missing_key():
    import socket

    import run
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        port = busy.getsockname()[1]
        assert run.free_port(port, tries=5) != port
    assert run.missing_key({"EXTRACTOR_MODEL": "gemini-3.5-flash-lite"}) == "GEMINI_API_KEY"
    assert run.missing_key({"EXTRACTOR_MODEL": "claude-haiku-5-5", "ANTHROPIC_API_KEY": "x"}) is None


CLEAN = BillFields(
    full_name="ΠΑΠΑΔΑΚΗΣ ΝΙΚΟΛΑΟΣ", supply_street="ΛΕΥΚΑΔΟΣ 27", supply_postal_code="11362", supply_city="",
    supply_area="ΑΘΗΝΑ", mailing_street="ΛΕΥΚΑΔΟΣ 27", mailing_postal_code="11362", mailing_city="ΑΘΗΝΑ",
    supply_number="1 00527419-03 6")


class Fixed:
    def __init__(self, model, fields):
        self.model, self.fields = model, fields

    def extract(self, images, prompt):
        return ExtractionResult(fields=self.fields, model=self.model, input_tokens=10, output_tokens=1, latency_ms=1)


@pytest.mark.parametrize("cheap,escalates", [(CLEAN, False), (NRG, True)])
def test_escalation_only_when_cheap_answer_is_risky(monkeypatch, cheap, escalates):
    strong = CLEAN.model_copy(update={"full_name": "STRONG"})
    monkeypatch.setattr(pipeline, "get_provider",
                        lambda m, retries=None: Fixed(m, cheap if m == "cheap" else strong))
    r = pipeline.run(make_pdf(), "cheap", 800, escalation_model="strong")
    assert bool(r["meta"]["escalated"]) is escalates
    assert r["meta"]["model"] == ("strong" if escalates else "cheap")
    assert r["meta"]["models_called"] == (["cheap", "strong"] if escalates else ["cheap"])


def test_disagreement_between_two_cheap_models_escalates():
    from app.validate import needs_escalation
    form, warnings = build_form(CLEAN)
    other = dict(form, street="ΛΕΥΚΑΔΟΣ 21")
    assert needs_escalation(form, warnings) == []
    assert needs_escalation(form, warnings, other) == ["διαφωνία street"]


def test_openai_provider_parses_structured_output(monkeypatch):
    import json
    from types import SimpleNamespace

    from app.providers import get_provider
    from app.providers import openai_provider

    sent = {}

    class FakeResponses:
        def create(self, **kwargs):
            sent.update(kwargs)
            usage = SimpleNamespace(input_tokens=1500, output_tokens=120,
                                    output_tokens_details=SimpleNamespace(reasoning_tokens=20))
            return SimpleNamespace(status="completed", incomplete_details=None, usage=usage,
                                   output_text=json.dumps(NRG.model_dump(), ensure_ascii=False))

    monkeypatch.setattr(openai_provider.openai, "OpenAI",
                        lambda **kw: SimpleNamespace(responses=FakeResponses()))
    p = get_provider("gpt-6-luna")
    assert isinstance(p, openai_provider.OpenAIProvider)
    r = p.extract([b"jpeg"], "prompt")
    assert r.fields == NRG
    assert (r.input_tokens, r.output_tokens) == (1500, 120)  # output already includes reasoning
    assert r.extra == {"reasoning_tokens": 20}
    assert sent["store"] is False and sent["text"]["format"]["strict"] is True


def test_settings_follow_env_and_empty_value_turns_feature_off(monkeypatch):
    monkeypatch.setenv("EXTRACTOR_MODEL", "cheap")
    monkeypatch.setenv("EXTRACTOR_ESCALATION_MODEL", "")
    monkeypatch.delenv("MAX_IMAGE_EDGE", raising=False)
    s = pipeline.settings()
    assert s["model"] == "cheap" and s["escalation_model"] is None and s["max_edge"] == 1000


def test_final_results_entry_has_time_tokens_cost_and_calculation(monkeypatch):
    from eval import final_results
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None: Fixed("gemini-3.5-flash-lite", CLEAN))
    r = pipeline.run(make_pdf(), "gemini-3.5-flash-lite", 800)
    truth = {f: [r["form"][f]] for f in ("full_name", "street", "postal_code", "city", "supply_number")}
    e = final_results.bill_entry("x.pdf", r, truth)
    out = final_results.build([e], {"model": "gemini-3.5-flash-lite"})
    assert e["correct_vs_ground_truth"] == "5/5"
    assert e["cost_eur"] > 0 and "€/$" in e["calculation"]
    assert out["totals"]["cost_eur"] == e["cost_eur"]
    assert "gemini-3.5-flash-lite" in out["prices_usd_per_1m_tokens"]
