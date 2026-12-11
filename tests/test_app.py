"""Offline tests: no API calls (the provider is replaced by a fake)."""
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import pipeline, preprocess
from app.providers.base import ExtractionResult
from app.schema import BillFields
from app.validate import build_form, format_supply_number

SAMPLES = Path(__file__).resolve().parent.parent / "samples"

NRG = BillFields(
    full_name="ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", supply_street="ΣΜΥΡΝΗΣ 22", supply_postal_code="13561",
    supply_city="ΑΓ.ΑΝΑΡΓΥΡΟΙ", mailing_street="ΣΜΥΡΝΗΣ 14", mailing_postal_code="13561",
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
    f = NRG.model_copy(update={"supply_street": "", "supply_city": "", "supply_postal_code": ""})
    form, warnings = build_form(f)
    assert form["street"] == "ΣΜΥΡΝΗΣ 14"
    assert any("Δεν βρέθηκε διεύθυνση παροχής" in w["message"] for w in warnings)


# --- preprocess -------------------------------------------------------------
def test_pdf_first_page_is_shrunk():
    imgs = preprocess.to_images((SAMPLES / "logariasmos_1.pdf").read_bytes(), max_edge=1000)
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
    pdf = (SAMPLES / "logariasmos_2.pdf").read_bytes()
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
