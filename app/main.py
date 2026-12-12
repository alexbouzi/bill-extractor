"""FastAPI app: upload a bill, get a pre-filled form, correct and submit.

Run: uvicorn app.main:app --reload
"""
import logging
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402

from app import pipeline, preprocess, storage, validate  # noqa: E402
from app.preprocess import UnsupportedFile  # noqa: E402
from app.providers import ExtractionError  # noqa: E402
from app.schema import Submission  # noqa: E402

MAX_BYTES = 10 * 1024 * 1024
STATIC = Path(__file__).parent / "static"

# One line per extraction: what ran, why, how long, how much. Never names, addresses or supply numbers.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("bill_extractor")

app = FastAPI(title="Bill extractor")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.post("/api/extract")
def extract(file: UploadFile = File(...)):
    # Sync def: FastAPI runs it in a thread pool, so the slow model call does not block others.
    rid = uuid.uuid4().hex[:8]  # ties the log line to what the user saw
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        log.warning("extract id=%s rejected=too_large bytes>%d", rid, MAX_BYTES)
        raise HTTPException(413, "Το αρχείο ξεπερνά τα 10 MB.")
    try:
        kind = preprocess.sniff(data)
        pages = preprocess.page_count(data)
        result = pipeline.run_configured(data)
    except UnsupportedFile as e:
        log.warning("extract id=%s rejected=unsupported bytes=%d reason=%r", rid, len(data), str(e))
        raise HTTPException(415, str(e))
    except ExtractionError as e:
        # The user can still fill the form by hand.
        log.error("extract id=%s failed bytes=%d errors=%r", rid, len(data), str(e))
        raise HTTPException(502, f"Η αυτόματη ανάγνωση απέτυχε: {e}")
    m = result["meta"]
    m["request_id"] = rid
    log.info("extract id=%s kind=%s pages=%d model=%s called=%s escalated=%s failed_models=%d "
             "warnings=%s tokens=%d/%d eur=%s time_ms=%d model_ms=%d",
             rid, kind, pages, m["model"], ",".join(m["models_called"]), ",".join(m["escalated"]) or "-",
             len(m["errors"]), ",".join(sorted({w["field"] for w in result["warnings"]})) or "-",
             m["input_tokens"], m["output_tokens"], (m["cost"] or {}).get("eur"), m["response_time_ms"], m["model_time_ms"])
    return result


@app.post("/api/submit")
def submit(sub: Submission):
    form = sub.form.model_dump()
    errors = [k for k, v in form.items() if not v.strip()]
    if errors:
        raise HTTPException(422, {"message": "Συμπλήρωσε όλα τα πεδία.", "fields": errors})
    if validate.format_postal_code(form["postal_code"])[1]:
        raise HTTPException(422, {"message": "Ο ΤΚ πρέπει να έχει 5 ψηφία.", "fields": ["postal_code"]})
    sub_id, corrected = storage.save(sub.extracted_form.model_dump(), form, sub.meta)
    log.info("submit id=%s request=%s corrected=%s", sub_id, sub.meta.get("request_id", "-"), ",".join(corrected) or "-")
    return {"id": sub_id, "corrected_fields": corrected}
