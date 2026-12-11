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
    monkeypatch.setattr(pipeline, "get_provider", lambda model: FakeProvider())
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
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

    monkeypatch.setattr(pipeline, "get_provider", lambda m: Down() if m == "primary" else FakeProvider())
    r = pipeline.run(make_pdf(), "primary", 800, fallback_model="backup")
    assert r["meta"]["model"] == "backup"
    assert r["meta"]["primary_error"] == "503"
    assert r["form"]["street"] == "ΣΜΥΡΝΗΣ 22"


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
