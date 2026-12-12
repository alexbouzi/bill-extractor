"""SQLite store for submissions. The bill file itself is never stored (data minimisation).

Keeping both the model's form and the user's final form lets us measure, per field,
how often users correct the model: the accuracy metric in production.
"""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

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
)"""


def _connect() -> sqlite3.Connection:
    path = Path(os.getenv("DB_PATH", "data/submissions.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(SCHEMA)
    return conn


# What we keep from the page's meta: measurements only, never free text from the client.
META_KEYS = ("request_id", "model","models_called", "escalated", "prompt_version", "max_edge_px", "calls",
             "response_time_ms", "model_time_ms", "input_tokens", "output_tokens")


def save(extracted: dict, submitted: dict, meta: dict) -> tuple[int, list[str]]:
    corrected = [k for k in submitted if submitted[k] != extracted.get(k)]
    cost = meta.get("cost")
    meta = {k: meta[k] for k in META_KEYS if k in meta} | {"cost_eur": cost.get("eur") if isinstance(cost, dict) else None}
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO submissions (created_at, model, prompt_version, extracted_json,"
            " submitted_json, corrected_fields, meta_json) VALUES (?,?,?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(), meta.get("model"), meta.get("prompt_version"),
             json.dumps(extracted, ensure_ascii=False), json.dumps(submitted, ensure_ascii=False),
             json.dumps(corrected), json.dumps(meta, ensure_ascii=False)),
        )
        return cur.lastrowid, corrected
