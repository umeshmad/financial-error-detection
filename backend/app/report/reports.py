import csv
from datetime import date, datetime, timezone
from io import StringIO
from typing import Optional
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from .. import models
from ..database import get_db
from ..deps import get_current_user

router = APIRouter(prefix="/api/reports", dependencies=[Depends(get_current_user)])


def get_transactions(db, status, doc_type, date_from, date_to):
    T = models.Transaction
    query = select(T)
    if status and status != "all":
        query = query.where(T.status == status)
    if doc_type and doc_type != "all":
        query = query.where(T.doc_type == doc_type)
    if date_from:
        query = query.where(T.txn_date >= date_from)
    if date_to:
        query = query.where(T.txn_date <= date_to)
    return db.scalars(query.order_by(T.id)).all()


def register_rows(transactions):
    rows = []
    for transaction in transactions:
        rows.append([
            transaction.txn_id,
            transaction.txn_date.isoformat() if transaction.txn_date else "",
            transaction.party or "",
            transaction.reference or "",
            transaction.doc_type,
            str(transaction.recorded_sum) if transaction.recorded_sum is not None else "",
            transaction.status,
        ])
    return rows


def csv_response(content, filename):
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/generate")
def generate_report(
    status: Optional[str] = None,
    doc_type: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
):
    transactions = get_transactions(db, status, doc_type, date_from, date_to)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Generated at", datetime.now(timezone.utc).isoformat()])
    writer.writerow(["Transactions included", len(transactions)])
    writer.writerow(["Status", "Count"])
    status_counts = {}
    for transaction in transactions:
        status_counts[transaction.status] = status_counts.get(transaction.status, 0) + 1
    for name in sorted(status_counts):
        writer.writerow([name, status_counts[name]])
    writer.writerow([])
    writer.writerow(["txn_id", "date", "party", "reference", "doc_type", "recorded_sum", "status"])
    writer.writerows(register_rows(transactions))
    return csv_response(output.getvalue(), "financial_report.csv")


@router.get("/export")
def export_register(
    status: Optional[str] = None,
    doc_type: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
):
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["txn_id", "date", "party", "reference", "doc_type", "recorded_sum", "status"])
    writer.writerows(register_rows(get_transactions(db, status, doc_type, date_from, date_to)))
    return csv_response(output.getvalue(), "transaction_register.csv")
