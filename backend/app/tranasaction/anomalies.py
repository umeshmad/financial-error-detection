from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from .. import models
from . import anomaly
from ..database import get_db
from ..deps import get_current_user
from .transactions import recheck, to_row
router = APIRouter(prefix="/api/anomalies", dependencies=[Depends(get_current_user)])
def to_anomaly_row(t):
    flagged_by = []
    ae_threshold = anomaly.threshold_for(t.doc_type)
    lof_threshold = anomaly.threshold_for(t.doc_type, "lof")
    if t.ae_score is not None and t.ae_score > ae_threshold:
        flagged_by.append("autoencoder")
    if t.lof_score is not None and t.lof_score > lof_threshold:
        flagged_by.append("lof")
    severity = max(
        (score / threshold for score, threshold in (
            (t.ae_score, ae_threshold),
            (t.lof_score, lof_threshold),
        ) if score is not None),
        default=None,
    )
    return {**to_row(t), "ae_score": t.ae_score, "lof_score": t.lof_score,
            "flagged_by": flagged_by,
            "severity": round(severity, 2) if severity is not None else None}
@router.get("/model")
def model_info():
    try:
        return anomaly.model_info()
    except FileNotFoundError as error:
        raise HTTPException(503, "Model files not found in the configured model folders") from error
@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    T = models.Transaction
    latest_ids = (
        select(func.max(T.id))
        .where(T.status != "valid")
        .group_by(T.party, T.reference, T.txn_date, T.doc_type)
    )
    scanned = db.scalar(select(func.count()).where(T.id.in_(latest_ids), T.ae_score.is_not(None))) or 0
    flagged = db.scalar(select(func.count()).where(T.id.in_(latest_ids), T.anomaly.is_(True))) or 0
    urgent = db.scalar(select(func.count()).where(T.id.in_(latest_ids), T.anomaly.is_(True), T.approved.is_(False))) or 0
    at_risk = db.scalar(select(func.sum(T.recorded_sum)).where(T.id.in_(latest_ids), T.anomaly.is_(True), T.approved.is_(False))) or 0
    under_review = db.scalar(select(func.count()).where(T.id.in_(latest_ids), T.anomaly.is_(True), T.status == "review")) or 0
    resolved = db.scalar(select(func.count()).where(T.id.in_(latest_ids), T.anomaly.is_(True), T.approved.is_(True))) or 0
    return {
        "scanned": scanned,
        "flagged": flagged,
        "flag_rate_pct": round(flagged / scanned * 100, 1) if scanned else 0,
        "urgent": urgent,
        "at_risk": float(at_risk),
        "under_review": under_review,
        "resolved": resolved,
        "cleared_pct": round(resolved / flagged * 100, 1) if flagged else 0,
    }
@router.get("")
def list_anomalies(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db)):
    try:
        anomaly.model_info()
    except FileNotFoundError as error:
        raise HTTPException(503, "Model files not found in the configured model folders") from error
    T = models.Transaction
    latest_ids = (
        select(func.max(T.id))
        .where(T.status != "valid")
        .group_by(T.party, T.reference, T.txn_date, T.doc_type)
    )
    query = select(T).where(T.id.in_(latest_ids), T.anomaly.is_(True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(T.ae_score.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [to_anomaly_row(t) for t in rows], "total": total, "page": page}
@router.post("/scan")
def scan(rescore_all: bool = False, db: Session = Depends(get_db)):
    # Fill either missing model score, or rescore all transactions when requested.
    T = models.Transaction
    query = (
        select(T)
        if rescore_all
        else select(T).where(or_(T.ae_score.is_(None), T.lof_score.is_(None)))
    )
    count = 0
    for t in db.scalars(query).all():
        document = db.get(models.Document, t.document_id)
        try:
            anomaly.score_transaction(t, document.extracted, db)
        except FileNotFoundError:
            raise HTTPException(503, "Model files not found in the models folder")
        if t.ae_score is not None:
            recheck(db, t)  # suspicious documents move to Review
            count += 1  # registers are not scored, so they are not counted
    db.commit()
    return {"scored": count}