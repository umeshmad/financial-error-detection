import hashlib
import json
from datetime import date
from typing import Optional,List
from fastapi import Query,HTTPException,Depends,APIRouter
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from .. import models
from ..tranasaction.checks import breakdown,judge,override_total, run_checks, summarize
from ..database import get_db
from ..deps import get_current_user
router=APIRouter(prefix="/api/transactions",dependencies=[Depends(get_current_user)])

def get_or_404(db,txn_id):
    transaction = db.scalar(select(models.Transaction).
                            where(models.Transaction.txn_id == txn_id))
    if transaction is None:
        raise HTTPException(404,f"{txn_id} not found")
    return transaction

def recheck(db,transaction):
    document=db.get(models.Document,transaction.document_id)
    problems=run_checks(transaction.doc_type,document.extracted)
    transaction.recorded_sum=summarize(transaction.doc_type,document.extracted,document.filename)["recorded_sum"]
    transaction.status = judge(problems, transaction.flagged, transaction.approved, transaction.anomaly)

def snapshot(t):
    return {"recorded_sum": str(t.recorded_sum),
            "status": t.status,
            "flagged": t.flagged, 
            "approved": t.approved
            }

def write_audit(db, txn_id, action, actor, before, after):

    last=db.scalar(select(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(1))
    prev_hash=last.entry_hash if last else "0"*64
    text=json.dumps([txn_id, action, actor, before, after, prev_hash], sort_keys=True)
    db.add(models.AuditLog(txn_id=txn_id, action=action, actor=actor, before=before, after=after,prev_hash=prev_hash, entry_hash=hashlib.sha256(text.encode()).hexdigest()))

def to_row(t):
    return {"txn_id": t.txn_id, "date": t.txn_date.isoformat() if t.txn_date else None, "party": t.party,
            "reference": t.reference, "doc_type": t.doc_type,
            "recorded_sum": float(t.recorded_sum) if t.recorded_sum is not None else None, "status": t.status}

def to_detail(db, t):
    document = db.get(models.Document, t.document_id)
    problems = run_checks(t.doc_type, document.extracted)
    is_bad = bool(problems)
    anomaly_score = None
    if t.ae_score is not None or t.lof_score is not None:
        from . import anomaly
        ratios = []
        if t.ae_score is not None:
            ae_thresh = anomaly.threshold_for(t.doc_type, "autoencoder") or 1.0
            ratios.append(float(t.ae_score) / float(ae_thresh))
        if t.lof_score is not None:
            lof_thresh = anomaly.threshold_for(t.doc_type, "lof") or 1.0
            ratios.append(float(t.lof_score) / float(lof_thresh))
        ratio = sum(ratios) / len(ratios)
        if is_bad:
            conf = max(5, min(49, round(100 / (1 + ratio))))
        else:
            conf = max(80, min(99, round(100 - ratio * 20)))
        anomaly_score = round(1.0 - conf / 100.0, 4)
    return {**to_row(t), "flagged": t.flagged, "approved": t.approved,
            "anomaly": bool(t.anomaly),
            "anomaly_score": anomaly_score,
            "document": {"id": document.id, "file": document.filename, "read_method": document.read_method},
            "extracted": document.extracted,
            "problems": problems,
            "breakdown": breakdown(t.doc_type, document.extracted)}

@router.get("/summary")
def summery(db:Session=Depends(get_db)):
    T = models.Transaction
    latest_ids = (
        select(func.max(T.id))
        .group_by(T.party, T.reference, T.txn_date, T.doc_type)
    )
    counts=dict(db.execute(select(T.status,func.count()).where(T.id.in_(latest_ids)).group_by(T.status)).all())
    total=sum(counts.values())
    def part(name):
        n=counts.get(name,0)
        return {"count": n, "pct": round(n / total * 100, 1) if total else 0}

    return {"total": total, "valid": part("valid"), "review": part("review"), "calc_error": part("calc_error")}

@router.get("")
def list_transactions(search:Optional[str]=None,status:Optional[str]=None,doc_type:Optional[str]=None,
                      date_from: Optional[date] = None, date_to: Optional[date] = None,
                      page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                      db:Session=Depends(get_db)):
    T = models.Transaction
    latest_ids = (
        select(func.max(T.id))
        .group_by(T.party, T.reference, T.txn_date, T.doc_type)
    )
    query = select(T).where(T.id.in_(latest_ids))
    if search:
        like = f"%{search}%"
        query = query.where(or_(T.party.like(like), T.txn_id.like(like), T.reference.like(like)))
    if status and status != "all":
        query = query.where(T.status == status)
    if doc_type and doc_type != "all":
        query = query.where(T.doc_type == doc_type)
    if date_from:
        query = query.where(T.txn_date >= date_from)
    if date_to:
        query = query.where(T.txn_date <= date_to)

    total=db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(T.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [to_row(t) for t in rows], "total": total, "page": page, "pages": max(1, -(-total // page_size))}

class IdsBody(BaseModel):
    txn_ids: List[str]
@router.post("/revalidate")
def revalidate(body: IdsBody, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    for txn_id in body.txn_ids:
        t = get_or_404(db, txn_id)
        before = snapshot(t)
        recheck(db, t)
        write_audit(db, txn_id, "revalidate", user.email, before, snapshot(t))
    db.commit()
    return {"checked": len(body.txn_ids)}

@router.post("/delete")
def delete_transactions(body: IdsBody, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    deleted = 0
    for txn_id in body.txn_ids:
        t = get_or_404(db, txn_id)
        db.delete(t)
        deleted += 1
    db.commit()
    return {"deleted": deleted}

@router.get("/{txn_id}")
def get_transaction(txn_id: str, db: Session = Depends(get_db)):
    return to_detail(db, get_or_404(db, txn_id))

@router.post("/{txn_id}/reconcile")
def reconcile(txn_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    t = get_or_404(db, txn_id)
    before = snapshot(t)
    document = db.get(models.Document, t.document_id)
    document.extracted = override_total(t.doc_type, document.extracted)  # new dict, so SQLAlchemy sees the change
    t.approved = True
    t.flagged = False
    recheck(db, t)
    write_audit(db, txn_id, "override_reconcile", user.email, before, snapshot(t))
    db.commit()
    return to_detail(db, t)

@router.post("/{txn_id}/flag")
def flag(txn_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    t = get_or_404(db, txn_id)
    before = snapshot(t)
    t.flagged = True
    t.approved = False
    recheck(db, t)
    write_audit(db, txn_id, "flag_review", user.email, before, snapshot(t))
    db.commit()
    return to_detail(db, t)





