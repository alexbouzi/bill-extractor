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
    rid = uuid.uuid4().hex[:12]  # extraction id: ties the log line, the page and the submission together
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        log.warning("extract id=%s rejected=too_large bytes>%d", rid, MAX_BYTES)
        raise HTTPException(413, "Το αρχείο ξεπερνά τα 10 MB.")
    failed = f"Η αυτόματη ανάγνωση απέτυχε (κωδικός {rid}). Συμπλήρωσε τα πεδία με το χέρι."
    try:
        kind = preprocess.sniff(data)
        pages = preprocess.page_count(data)
        result = pipeline.run_configured(data)
    except UnsupportedFile as e:
        log.warning("extract id=%s rejected=unsupported bytes=%d reason=%r", rid, len(data), str(e))
        raise HTTPException(415, str(e))
    except ExtractionError as e:
        # Provider messages hold only codes, never model output. The page gets a plain message and the id.
        log.error("extract id=%s failed bytes=%d errors=%r", rid, len(data), str(e))
        raise HTTPException(502, failed)
    except Exception as e:  # noqa: BLE001 - anything else: still a usable page (manual entry), no stack trace out
        log.error("extract id=%s crashed type=%s", rid, type(e).__name__)
        raise HTTPException(502, failed)
    m = result["meta"]
    m["request_id"] = rid
    storage.save_extraction(rid, result["form"], m)
    log.info("extract id=%s kind=%s pages=%d model=%s called=%s escalated=%s failed_models=%d "
             "warnings=%s doc=%s tokens=%d/%d eur=%s cost_complete=%s time_ms=%d model_ms=%d",
             rid, kind, pages, m["model"], ",".join(m["models_called"]), ",".join(m["escalated"]) or "-",
             len(m["errors"]), ",".join(sorted({w["field"] for w in result["warnings"]})) or "-",
             m["document_type"] or "-", m["input_tokens"], m["output_tokens"], (m["cost"] or {}).get("eur"),
             m["cost_complete"], m["response_time_ms"], m["model_time_ms"])
    if m["errors"] or m["escalation_error"]:
        log.warning("extract id=%s model_errors=%r escalation_error=%r", rid, m["errors"], m["escalation_error"])
    return _for_the_page(result)


def _for_the_page(result: dict) -> dict:
    """The page gets which models failed, not the error texts: those stay in the server log."""
    m = result["meta"]
    failed = []  # models of the fallback chain that failed before one answered (the first "ok")
    for a in m["attempts"]:
        if a["outcome"] == "ok":
            break
        if not a.get("step"):
            failed.append(a["model"])
    meta = {k: v for k, v in m.items() if k not in ("errors", "attempts", "escalation_error")}
    meta |= {"failed_models": failed, "escalation_failed": bool(m["escalation_error"]),
             "attempts": [{k: a[k] for k in ("model", "step", "outcome", "ms") if k in a} for a in m["attempts"]]}
    return {**result, "meta": meta}


def _reject(status: int, message: str, fields: list[str] = (), confirm: str | None = None):
    raise HTTPException(status, {"message": message, "fields": list(fields), **({"confirm": confirm} if confirm else {})})


@app.post("/api/submit")
def submit(sub: Submission):
    # The same rules as the form's warnings, enforced here: the page's checks can be bypassed.
    form, bad, message, confirm = validate.check_submission(sub.form.model_dump(), sub.confirmed)
    if bad:
        _reject(422, message, bad, confirm)
    if sub.extraction_id:
        found = storage.get_extraction(sub.extraction_id)
        if not found:
            _reject(404, "Η ανάγνωση δεν βρέθηκε ή έληξε (24 ώρες). Ανέβασε ξανά τον λογαριασμό.")
        if found[1].get("document_type") == "other":
            _reject(422, validate.NOT_ELECTRICITY)
    try:
        sub_id, corrected, repeated = storage.save(form, sub.extraction_id)
    except storage.Conflict:
        _reject(409, "Αυτός ο λογαριασμός έχει ήδη υποβληθεί με άλλα στοιχεία.")
    log.info("submit id=%s extraction=%s corrected=%s repeated=%s", sub_id, sub.extraction_id or "manual",
             ",".join(corrected) or "-", repeated)
    return {"id": sub_id, "corrected_fields": corrected, "already_submitted": repeated}
