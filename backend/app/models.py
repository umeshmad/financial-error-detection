from datetime import datetime,date
from sqlalchemy import Boolean, String, DateTime, func,Float,Numeric,ForeignKey,JSON,Date
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base
from typing import Optional
from decimal import Decimal

class User(Base):
    __tablename__="users"

    id:Mapped[int]=mapped_column(primary_key=True)
    email:Mapped[str]=mapped_column(String(225),unique=True,index=True)
    full_name:Mapped[str]=mapped_column(String(500))
    hashed_password:Mapped[str]=mapped_column(String(200))
    role:Mapped[str]=mapped_column(String(225),default="Accountant")
    is_active:Mapped[bool]=mapped_column(Boolean,default=True)
    created_at:Mapped[datetime]=mapped_column(DateTime,server_default=func.now())

class Document(Base):
    __tablename__="Document"
    id:Mapped[int]=mapped_column(primary_key=True)
    owner_id:Mapped[int]=mapped_column(ForeignKey("users.id"))
    filename:Mapped[str]=mapped_column(String(255))
    stored_path:Mapped[str]=mapped_column(String(500))
    document_type: Mapped[str] = mapped_column(String(40))
    read_method: Mapped[str] = mapped_column(String(40))  # "text" or "text,OCR"
    extracted: Mapped[Optional[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
# 3) One row per document in the Transactions table on screen
class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    txn_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("Document.id"))
    doc_type: Mapped[str] = mapped_column(String(40), index=True)
    txn_date: Mapped[Optional[date]] = mapped_column(Date, index=True)
    party: Mapped[Optional[str]] = mapped_column(String(200), index=True) 
    reference: Mapped[Optional[str]] = mapped_column(String(100), index=True)  
    recorded_sum: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2)) 
    status: Mapped[str] = mapped_column(String(15), index=True, default="valid") 
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    ae_score: Mapped[Optional[float]] = mapped_column(Float)  
    if_score: Mapped[Optional[float]] = mapped_column(Float)  
    anomaly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    txn_id: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120))
    before: Mapped[Optional[dict]] = mapped_column(JSON)
    after: Mapped[Optional[dict]] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
 

    

