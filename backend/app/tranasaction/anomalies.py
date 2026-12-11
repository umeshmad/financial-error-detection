import json
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .. import models
from . import anomaly
from ..database import get_db
from ..deps import get_current_user
from .transactions import recheck, to_row
router = APIRouter(prefix="/api/anomalies", dependencies=[Depends(get_current_user)])
def to_anomaly_row(t, config):
    flagged_by = []
    if t.ae_score is not None and t.ae_score > config["autoencoder_threshold"]:
        flagged_by.append("autoencoder")
    if t.if_score is not None and t.if_score > config["isolation_forest_threshold"]:
        flagged_by.append("isolation_forest")
    return {**to_row(t), "ae_score": t.ae_score, "if_score": t.if_score, "flagged_by": flagged_by,
            "severity": round(t.ae_score / config["autoencoder_threshold"], 2) if t.ae_score else None}
def read_config():
    try:
        return json.loads((anomaly.MODEL_DIR / "config.json").read_text())
    except FileNotFoundError:
        raise HTTPException(503, "Model files not found in the models folder")
@router.get("/model")
def model_info():
    # Facts about the trained model, e.g. for an "About this model" card.
    config = read_config()
    info = {k: config[k] for k in ("percentile", "autoencoder_threshold", "isolation_forest_threshold", "train_rows", "features")}
    metrics_file = anomaly.MODEL_DIR / "metrics.json"
    info["metrics"] = json.loads(metrics_file.read_text()) if metrics_file.exists() else None
    return info
@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    T = models.Transaction
    scanned = db.scalar(select(func.count()).where(T.ae_score.is_not(None)))
    flagged = db.scalar(select(func.count()).where(T.anomaly.is_(True)))
    return {"scanned": scanned, "flagged": flagged, "flag_rate_pct": round(flagged / scanned * 100, 1) if scanned else 0}
@router.get("")
def list_anomalies(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), db: Session = Depends(get_db)):
    config = read_config()
    T = models.Transaction
    query = select(T).where(T.anomaly.is_(True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(T.ae_score.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [to_anomaly_row(t, config) for t in rows], "total": total, "page": page}
@router.post("/scan")
def scan(rescore_all: bool = False, db: Session = Depends(get_db)):
    # Scores transactions that have no score yet (or all of them). Useful for rows uploaded before the model was added.
    T = models.Transaction
    query = select(T) if rescore_all else select(T).where(T.ae_score.is_(None))
    count = 0
    for t in db.scalars(query).all():
        document = db.get(models.Document, t.document_id)
        try:
            anomaly.score_transaction(t, document.extracted)
        except FileNotFoundError:
            raise HTTPException(503, "Model files not found in the models folder")
        if t.ae_score is not None:
            recheck(db, t)  # suspicious documents move to Review
            count += 1  # registers are not scored, so they are not counted
    db.commit()
    return {"scored": count}