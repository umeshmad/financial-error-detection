import os
import uuid
from datetime import datetime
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
        file_bytes = upload_file.file.read()
        # Step 1: read the file with your extractor
        try:
            result = extract_document(file_bytes, upload_file.filename, document_type)
        except Exception as error:
            results.append({"filename": upload_file.filename, "status": "failed", "error": str(error)})
            continue
        # Step 2: only the five supported types are stored
        if result["document_type"] not in SUPPORTED_TYPES:
            results.append({"filename": upload_file.filename, "status": "unsupported",
                            "error": "Could not identify the document type"})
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
        try:
            score_transaction(transaction, document.extracted)  # model check
            transaction.status = judge(problems, False, False, transaction.anomaly)  # suspicious -> Review
        except Exception as error:
            print("anomaly scoring skipped:", error)  # upload must still work
        db.commit()
        results.append({"filename": upload_file.filename, "document_type": document.document_type,
                        "txn_id": transaction.txn_id, "status": transaction.status, "problems": problems})
    return results