from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .database import Base, engine
from . import models  # noqa: F401  (registers the tables)
from .login import auth
from .upload import document
from .tranasaction import anomalies, transactions
from .dashboard import dashboard
from .report import reports


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)   # creates missing tables
    yield


app = FastAPI(title="FinSight AI API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(document.router)
app.include_router(transactions.router)
app.include_router(anomalies.router)
app.include_router(dashboard.router)
app.include_router(reports.router)


@app.get("/health")
@app.get("/api/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))   # fails if MySQL is not reachable
    return {"status": "ok"}