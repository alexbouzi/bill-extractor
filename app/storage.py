"""SQLite store. The bill file itself is never stored (data minimisation).

- extractions: what the model filled in, kept on the server for 24 hours under the extraction id,
  so the page cannot change what we compare against.
- submissions: the user's final form, linked to its extraction. Comparing the two gives, per field,
  how often users correct the model: the accuracy metric in production.
"""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.validate import _same

SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    extracted_json TEXT NOT NULL,
    submitted_json TEXT NOT NULL,
    corrected_fields TEXT NOT NULL,
    meta_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS extractions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    form_json TEXT NOT NULL,
    meta_json TEXT NOT NULL
);
"""
KEEP_EXTRACTIONS = timedelta(hours=24)  # long enough to finish a form, short for personal data


class Conflict(Exception):
    """The extraction was already submitted with different values."""


def _connect() -> sqlite3.Connection:
    path = Path(os.getenv("DB_PATH", "data/submissions.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    if "extraction_id" not in {r[1] for r in conn.execute("PRAGMA table_info(submissions)")}:
        conn.execute("ALTER TABLE submissions ADD COLUMN extraction_id TEXT")  # databases from earlier versions
    # One submission per extraction: a double click or a retried request cannot count twice.
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_submission_per_extraction ON submissions(extraction_id)")
    return conn


# What we keep from the extraction's meta: measurements only, never field values.
META_KEYS = ("request_id", "model", "models_called", "escalated", "document_type", "prompt_version", "max_edge_px",
             "calls", "attempts", "response_time_ms", "model_time_ms", "input_tokens", "output_tokens", "cost_complete")


def _measurements(meta: dict) -> dict:
    cost = meta.get("cost")
    attempts = [{k: a[k] for k in ("model", "step", "outcome", "ms") if k in a} for a in meta.get("attempts", [])]
    return ({k: meta[k] for k in META_KEYS if k in meta} | {"attempts": attempts}
            | {"cost_eur": cost.get("eur") if isinstance(cost, dict) else None})


def save_extraction(extraction_id: str, form: dict, meta: dict) -> None:
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        conn.execute("DELETE FROM extractions WHERE created_at < ?", ((now - KEEP_EXTRACTIONS).isoformat(),))
        conn.execute("INSERT INTO extractions (id, created_at, form_json, meta_json) VALUES (?,?,?,?)",
                     (extraction_id, now.isoformat(), json.dumps(form, ensure_ascii=False),
                      json.dumps(_measurements(meta), ensure_ascii=False)))


def get_extraction(extraction_id: str) -> tuple[dict, dict] | None:
    with _connect() as conn:
        row = conn.execute("SELECT form_json, meta_json FROM extractions WHERE id = ?", (extraction_id,)).fetchone()
    return (json.loads(row[0]), json.loads(row[1])) if row else None


def corrected_fields(extracted: dict, submitted: dict) -> list[str]:
    return [k for k in submitted if not _same(k, submitted[k], extracted.get(k, ""))]


def save(submitted: dict, extraction_id: str | None = None) -> tuple[int, list[str], bool]:
    """Store a submission. Returns (id, corrected fields, already_saved).

    With an extraction id: compared with the server's copy of the model's form; sending the same
    form again returns the first id, a different form raises Conflict.
    Without one (the reading failed, typed by hand): stored as a manual entry, nothing to compare.
    """
    found = get_extraction(extraction_id) if extraction_id else None
    if extraction_id and not found:
        raise KeyError(extraction_id)
    extracted, meta = found if found else ({}, {"manual": True})
    corrected = corrected_fields(extracted, submitted) if found else []
    with _connect() as conn:
        if extraction_id:
            row = conn.execute("SELECT id, submitted_json FROM submissions WHERE extraction_id = ?",
                               (extraction_id,)).fetchone()
            if row:
                if json.loads(row[1]) != submitted:
                    raise Conflict(extraction_id)
                return row[0], corrected, True
        try:
            cur = conn.execute(
                "INSERT INTO submissions (created_at, model, prompt_version, extracted_json, submitted_json,"
                " corrected_fields, meta_json, extraction_id) VALUES (?,?,?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), meta.get("model"), meta.get("prompt_version"),
                 json.dumps(extracted, ensure_ascii=False), json.dumps(submitted, ensure_ascii=False),
                 json.dumps(corrected), json.dumps(meta, ensure_ascii=False), extraction_id),
            )
        except sqlite3.IntegrityError:  # the same extraction submitted at the same moment by another request
            raise Conflict(extraction_id)
        return cur.lastrowid, corrected, False
