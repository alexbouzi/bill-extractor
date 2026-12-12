"""HTTP endpoints (app/main.py) with a fake model: upload, submit, rejections, logs."""
import json
import sqlite3

from tests.fakes import make_pdf


def test_extract_and_submit(client, tmp_path):
    r = client.post("/api/extract", files={"file": ("b.pdf", make_pdf(2), "application/pdf")})
    assert r.status_code == 200
    data = r.json()
    assert data["form"]["street"] == "ΣΜΥΡΝΗΣ 22"
    assert data["meta"]["calls"] == 1 and data["meta"]["request_id"]

    form = dict(data["form"], supply_number="1 07214837-09 4")
    meta = dict(data["meta"], note="free text from the client")
    r = client.post("/api/submit", json={"form": form, "extracted_form": data["form"], "meta": meta})
    assert r.status_code == 200
    assert r.json()["corrected_fields"] == ["supply_number"]

    stored = json.loads(sqlite3.connect(tmp_path / "t.db").execute("SELECT meta_json FROM submissions").fetchone()[0])
    assert stored["request_id"] == data["meta"]["request_id"]
    assert "note" not in stored and "cost_eur" in stored  # only known measurements are kept


def test_submit_rejects_bad_postal_code(client):
    form = {"full_name": "Α", "street": "Β 1", "postal_code": "123", "city": "Γ", "supply_number": "1"}
    r = client.post("/api/submit", json={"form": form, "extracted_form": form})
    assert r.status_code == 422


def test_submit_rejects_oversized_meta(client):
    form = {"full_name": "Α", "street": "Β 1", "postal_code": "12345", "city": "Γ", "supply_number": "1"}
    r = client.post("/api/submit", json={"form": form, "extracted_form": form, "meta": {"x": "y" * 50_000}})
    assert r.status_code == 422


def test_unsupported_upload(client):
    r = client.post("/api/extract", files={"file": ("x.gif", b"GIF89a", "image/gif")})
    assert r.status_code == 415


def test_broken_upload_is_415_not_500(client):
    r = client.post("/api/extract", files={"file": ("b.pdf", b"%PDF-1.4 broken", "application/pdf")})
    assert r.status_code == 415
    assert "χαλασμένο" in r.json()["detail"]


def test_log_line_has_measurements_but_no_personal_data(client, caplog):
    caplog.set_level("INFO", logger="bill_extractor")
    client.post("/api/extract", files={"file": ("b.pdf", make_pdf(), "application/pdf")})
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("extract id="))
    assert "called=fake" in line and "tokens=1000/100" in line and "warnings=" in line
    for personal in ("ΚΑΡΑΓΙΑΝΝΗ", "ΣΜΥΡΝΗΣ", "13561", "07214837"):
        assert personal not in line
