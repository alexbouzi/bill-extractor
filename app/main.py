"""FastAPI app: upload a bill, get a pre-filled form, correct and submit.

Run: uvicorn app.main:app --reload
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402

from app import pipeline, storage, validate  # noqa: E402
from app.preprocess import UnsupportedFile  # noqa: E402
from app.providers import ExtractionError  # noqa: E402
from app.schema import Submission  # noqa: E402

MAX_BYTES = 10 * 1024 * 1024
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Bill extractor")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.post("/api/extract")
def extract(file: UploadFile = File(...)):
    # Sync def: FastAPI runs it in a thread pool, so the slow model call does not block others.
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Το αρχείο ξεπερνά τα 10 MB.")
    model = os.getenv("EXTRACTOR_MODEL", "gemini-3.5-flash-lite")
    max_edge = int(os.getenv("MAX_IMAGE_EDGE", "1000"))
    try:
        return pipeline.run(data, model, max_edge,
                            fallback_models=os.getenv("EXTRACTOR_FALLBACK_MODEL", ""),
                            escalation_model=os.getenv("EXTRACTOR_ESCALATION_MODEL") or None)
    except UnsupportedFile as e:
        raise HTTPException(415, str(e))
    except ExtractionError as e:
        # The user can still fill the form by hand.
        raise HTTPException(502, f"Η αυτόματη ανάγνωση απέτυχε: {e}")


@app.post("/api/submit")
def submit(sub: Submission):
    form = sub.form.model_dump()
    errors = [k for k, v in form.items() if not v.strip()]
    if errors:
        raise HTTPException(422, {"message": "Συμπλήρωσε όλα τα πεδία.", "fields": errors})
    if validate.format_postal_code(form["postal_code"])[1]:
        raise HTTPException(422, {"message": "Ο ΤΚ πρέπει να έχει 5 ψηφία.", "fields": ["postal_code"]})
    sub_id, corrected = storage.save(sub.extracted_form.model_dump(), form, sub.meta)
    return {"id": sub_id, "corrected_fields": corrected}
