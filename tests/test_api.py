"""HTTP endpoints (app/main.py) with a fake model: upload, submit, rejections, logs."""
import json
import sqlite3

import pytest

from app import pipeline
from tests.fakes import CLEAN, Down, Fixed, make_pdf

GOOD = {"full_name": "ΠΑΠΑΔΑΚΗΣ ΝΙΚΟΛΑΟΣ", "street": "ΛΕΥΚΑΔΟΣ 27", "postal_code": "11362", "city": "ΑΘΗΝΑ",
        "supply_number": "1 00527419-03 6"}


def upload(client, pages=2):
    r = client.post("/api/extract", files={"file": ("b.pdf", make_pdf(pages), "application/pdf")})
    assert r.status_code == 200
    return r.json()


def test_extract_then_submit_compares_with_the_servers_copy(client, tmp_path):
    data = upload(client)
    assert data["form"]["street"] == "ΣΜΥΡΝΗΣ 22" and data["meta"]["request_id"]
    form = dict(data["form"], supply_number="1 07214837-09 4")  # the user adds the missing 12th digit
    r = client.post("/api/submit", json={"form": form, "extraction_id": data["meta"]["request_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["corrected_fields"] == ["supply_number"]

    db = sqlite3.connect(tmp_path / "t.db")
    meta, extracted = db.execute("SELECT meta_json, extracted_json FROM submissions").fetchone()
    assert json.loads(meta)["request_id"] == data["meta"]["request_id"]
    assert json.loads(extracted) == data["form"]  # stored by the server at extraction time, not sent by the page


def test_submit_ignores_what_the_page_claims_the_model_said(client):
    data = upload(client)
    form = dict(data["form"], supply_number="1 07214837-09 4")
    body = {"form": form, "extraction_id": data["meta"]["request_id"], "extracted_form": form, "meta": {"x": 1}}
    r = client.post("/api/submit", json=body)
    assert r.json()["corrected_fields"] == ["supply_number"]  # a forged extracted_form cannot hide the correction


def test_same_submission_twice_returns_the_same_id_and_a_changed_one_is_409(client):
    data = upload(client)
    body = {"form": dict(data["form"], supply_number="1 07214837-09 4"), "extraction_id": data["meta"]["request_id"]}
    first, again = client.post("/api/submit", json=body), client.post("/api/submit", json=body)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"] and again.json()["already_submitted"]
    body["form"] = dict(body["form"], city="ΑΛΛΗ")
    assert client.post("/api/submit", json=body).status_code == 409


def test_unknown_extraction_id_is_404(client):
    r = client.post("/api/submit", json={"form": GOOD, "extraction_id": "nope"})
    assert r.status_code == 404


def test_manual_entry_without_extraction_is_accepted(client):
    r = client.post("/api/submit", json={"form": GOOD})
    assert r.status_code == 200 and r.json()["corrected_fields"] == []


@pytest.mark.parametrize("field,value", [("postal_code", "ABC12345"), ("postal_code", "1234"),
                                         ("supply_number", "123"), ("supply_number", "1 0052A419-03 6")])
def test_submit_rejects_bad_values(client, field, value):
    r = client.post("/api/submit", json={"form": dict(GOOD, **{field: value})})
    assert r.status_code == 422 and r.json()["detail"]["fields"] == [field]


def test_postal_code_keeps_leading_zero_and_spaces_are_fine(client, tmp_path):
    r = client.post("/api/submit", json={"form": dict(GOOD, postal_code="051 00")})
    assert r.status_code == 200
    stored = sqlite3.connect(tmp_path / "t.db").execute("SELECT submitted_json FROM submissions").fetchone()[0]
    assert json.loads(stored)["postal_code"] == "05100"


def test_eleven_digit_supply_number_needs_explicit_confirmation(client):
    form = dict(GOOD, supply_number="1-07214837-09")
    r = client.post("/api/submit", json={"form": form})
    assert r.status_code == 422 and r.json()["detail"]["confirm"] == "supply_number"
    r = client.post("/api/submit", json={"form": form, "confirmed": ["supply_number"]})
    assert r.status_code == 200


def test_submit_of_a_gas_bill_is_blocked(client, monkeypatch):
    from app.schema import BillFieldsV5
    gas = BillFieldsV5(**CLEAN.model_dump(), document_type="other", supply_address_label="Διεύθυνση ακινήτου")
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: Fixed("fake", gas))
    data = upload(client)
    assert any(w["field"] == "document" for w in data["warnings"])
    r = client.post("/api/submit", json={"form": GOOD, "extraction_id": data["meta"]["request_id"]})
    assert r.status_code == 422 and "ρεύματος" in r.json()["detail"]["message"]


def test_unsupported_upload(client):
    r = client.post("/api/extract", files={"file": ("x.gif", b"GIF89a", "image/gif")})
    assert r.status_code == 415


def test_broken_upload_is_415_not_500(client):
    r = client.post("/api/extract", files={"file": ("b.pdf", b"%PDF-1.4 broken", "application/pdf")})
    assert r.status_code == 415
    assert "χαλασμένο" in r.json()["detail"]


def test_all_models_down_is_502_with_a_plain_message(client, monkeypatch):
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: Down(m))
    r = client.post("/api/extract", files={"file": ("b.pdf", make_pdf(), "application/pdf")})
    assert r.status_code == 502 and "με το χέρι" in r.json()["detail"]


def test_log_line_has_measurements_but_no_personal_data(client, caplog):
    caplog.set_level("INFO", logger="bill_extractor")
    upload(client, pages=1)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("extract id="))
    assert "called=fake" in line and "tokens=1000/100" in line and "warnings=" in line
    for personal in ("ΚΑΡΑΓΙΑΝΝΗ", "ΣΜΥΡΝΗΣ", "13561", "07214837"):
        assert personal not in line


def test_page_gets_failed_model_names_not_error_texts(client, monkeypatch):
    monkeypatch.setenv("EXTRACTOR_FALLBACK_MODEL", "backup")
    monkeypatch.setenv("EXTRACTOR_ESCALATION_MODEL", "")
    monkeypatch.setattr(pipeline, "get_provider",
                        lambda m, retries=None, **kw: Fixed(m, CLEAN) if m == "backup" else Down(m))
    meta = upload(client)["meta"]
    assert meta["failed_models"] == ["gemini-3.5-flash-lite"] and meta["escalation_failed"] is False
    assert "errors" not in meta and "escalation_error" not in meta
    assert all("error" not in a for a in meta["attempts"])
