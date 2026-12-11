from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .. import models
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(get_current_user)])


@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    T = models.Transaction
    status_counts = dict(db.execute(select(T.status, func.count()).group_by(T.status)).all())
    return {
        "transactions": db.scalar(select(func.count()).select_from(T)) or 0,
        "documents": db.scalar(select(func.count()).select_from(models.Document)) or 0,
        "valid": status_counts.get("valid", 0),
        "review": status_counts.get("review", 0),
        "calc_error": status_counts.get("calc_error", 0),
        "approved": db.scalar(select(func.count()).where(T.approved.is_(True))) or 0,
        "anomalies": db.scalar(select(func.count()).where(T.anomaly.is_(True))) or 0,
    }
