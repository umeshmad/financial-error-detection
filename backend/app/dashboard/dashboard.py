from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .. import models
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(get_current_user)])


@router.get("/summary")
def summary(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    T = models.Transaction
    D = models.Document
    status_counts = dict(db.execute(select(T.status, func.count()).group_by(T.status)).all())
    total_txns = db.scalar(select(func.count()).select_from(T)) or 0
    total_docs = db.scalar(select(func.count()).select_from(D).where(D.owner_id == current_user.id)) or 0
    parsed_docs = db.scalar(select(func.count()).where(D.owner_id == current_user.id, D.extracted.is_not(None))) or 0
    avg_amount = db.scalar(select(func.avg(T.recorded_sum)).where(T.recorded_sum.is_not(None)))
    approved_count = db.scalar(select(func.count()).where(T.approved.is_(True))) or 0
    anomaly_count = db.scalar(select(func.count()).where(T.anomaly.is_(True))) or 0
    avg_ae = db.scalar(select(func.avg(T.ae_score)).where(T.anomaly.is_(True), T.ae_score.is_not(None)))

    return {
        "transactions": total_txns,
        "documents": total_docs,
        "valid": status_counts.get("valid", 0),
        "review": status_counts.get("review", 0),
        "calc_error": status_counts.get("calc_error", 0),
        "approved": approved_count,
        "anomalies": anomaly_count,
        "avg_amount": round(float(avg_amount), 2) if avg_amount is not None else None,
        "parsed_pct": round((total_txns / total_docs) * 100, 1) if total_docs > 0 else None,
        "ocr_valid_pct": round((parsed_docs / total_docs) * 100, 1) if total_docs > 0 else None,
        "anomaly_conf": round(float(avg_ae) * 100, 1) if avg_ae is not None else None,
        "approved_pct": round((approved_count / total_txns) * 100, 1) if total_txns > 0 else None,
    }
