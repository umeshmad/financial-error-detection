import os
import time
import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session
from .. import models
from ..tranasaction.anomaly import score_transaction
from ..tranasaction.checks import SUPPORTED_TYPES, judge, run_checks, summarize
from ..database import get_db
from ..deps import get_current_user
from ..upload.extractor import extract_document
router = APIRouter(prefix="/api/documents")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
logger = logging.getLogger(__name__)


def phase(name: str, status: str, detail: Optional[str] = None) -> dict[str, str]:
    result = {"name": name, "status": status}
    if detail:
        result["detail"] = detail
    return result


def make_transaction(db, document):
    # Builds the Transaction row for a saved Document.
    problems = run_checks(document.document_type, document.extracted)
    fields = summarize(document.document_type, document.extracted, document.filename)
    transaction = models.Transaction(
        txn_id="TMP-" + uuid.uuid4().hex[:12],  # replaced below once the row has an id
        document_id=document.id,
        doc_type=document.document_type,
        status=judge(problems, False, False),
        **fields,
    )
    db.add(transaction)
    db.flush()  # gives the row its id
    transaction.txn_id = f"TXN-{datetime.now().year}-{transaction.id:05d}"
    return transaction, problems
@router.post("/upload")
def upload(
    files: List[UploadFile] = File(...),
    document_type: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    results = []
    for upload_file in files:
        t_start = time.perf_counter()
        ts_received = datetime.now(timezone.utc)
        file_bytes = upload_file.file.read()
        # Step 1: read the file with your extractor
        try:
            result = extract_document(file_bytes, upload_file.filename, document_type)
            t_extract = time.perf_counter()
            ts_extract = datetime.now(timezone.utc)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            results.append({
                "filename": upload_file.filename,
                "status": "failed",
                "error": str(error),
                "phases": [
                    phase("Upload", "complete"),
                    phase("Extraction", "failed"),
                ],
            })
            continue
        # Step 2: only the five supported types are stored
        if result["document_type"] not in SUPPORTED_TYPES:
            results.append({
                "filename": upload_file.filename,
                "status": "unsupported",
                "error": "Could not identify the document type",
                "phases": [
                    phase("Upload", "complete"),
                    phase("Extraction", "complete"),
                    phase("Classification", "failed"),
                    phase("Validation", "not_run"),
                    phase("Anomaly scoring", "not_run"),
                    phase("Save transaction", "not_run"),
                ],
            })
            continue
        # Step 3: keep a copy of the file on disk
        stored_path = os.path.join(UPLOAD_DIR, uuid.uuid4().hex + "_" + os.path.basename(upload_file.filename))
        with open(stored_path, "wb") as out:
            out.write(file_bytes)
        # Step 4: save the Document row, then its Transaction row
        document = models.Document(owner_id=user.id, filename=upload_file.filename, stored_path=stored_path,
                                   document_type=result["document_type"], read_method=",".join(result["pages_read_by"]),
                                   extracted=result["data"])
        db.add(document)
        db.flush()
        transaction, problems = make_transaction(db, document)
        t_validate = time.perf_counter()
        ts_validate = datetime.now(timezone.utc)
        score_result = None
        scoring_error = None
        try:
            score_result = score_transaction(transaction, document.extracted, db)
            transaction.status = judge(problems, False, False, transaction.anomaly)  # suspicious -> Review
        except (FileNotFoundError, OSError, RuntimeError, ValueError):
            logger.exception("Anomaly scoring failed for uploaded document id %s", document.id)
            scoring_error = "Anomaly scoring failed; the saved transaction needs review."
            if transaction.status == "valid":
                transaction.status = "review"
        t_anomaly = time.perf_counter()
        ts_anomaly = datetime.now(timezone.utc)
        db.commit()
        t_end = time.perf_counter()
        ts_end = datetime.now(timezone.utc)
        scoring_status = (
            "complete" if score_result is not None
            else "failed" if scoring_error
            else "not_applicable"
        )
        response = {
            "filename": upload_file.filename,
            "document_type": document.document_type,
            "txn_id": transaction.txn_id,
            "status": transaction.status,
            "problems": problems,
            "phases": [
                phase("Upload", "complete"),
                phase("Extraction", "complete"),
                phase("Validation", "complete", f"{len(problems)} finding(s)"),
                phase(
                    "Anomaly scoring",
                    scoring_status,
                    "No model is configured for this document type." if scoring_status == "not_applicable" else None,
                ),
                phase("Save transaction", "complete"),
            ],
            "telemetry": {
                "total_seconds": round(t_end - t_start, 2),
                "steps": [
                    {"label": "1. Document received", "timestamp": ts_received.isoformat(), "duration_seconds": None},
                    {"label": "2. Content extraction", "timestamp": ts_extract.isoformat(), "duration_seconds": round(t_extract - t_start, 2)},
                    {"label": "3. Rule-based validation", "timestamp": ts_validate.isoformat(), "duration_seconds": round(t_validate - t_extract, 2)},
                    {"label": "4. Anomaly analysis completed", "timestamp": ts_anomaly.isoformat(), "duration_seconds": round(t_anomaly - t_validate, 2)},
                    {"label": "5. Transaction saved", "timestamp": ts_end.isoformat(), "duration_seconds": round(t_end - t_anomaly, 2)},
                ],
            },
        }
        if score_result is not None:
            response["scores"] = {
                "autoencoder": score_result["ae_score"],
                "lof": score_result["lof_score"],
                "anomaly": score_result["anomaly"],
                "signals": score_result["signals"],
            }
        if scoring_error:
            response["error"] = scoring_error
        results.append(response)
    return results