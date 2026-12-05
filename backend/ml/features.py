import numpy as np
import pandas as pd

AMOUNT_COLS = ["subtotal", "tax", "total", "payment", "balance", "unit_price"]
OTHER_COLS = ["quantity", "payment_delay_days", "num_line_items"]
OPTIONAL_NUMERIC = ["discount", "discount_amount"]
DOC_TYPES = ["sales_invoice", "payment_receipt", "credit_note", "supplier_invoice", "payment_voucher",
             "bank_statement", "journal_voucher", "purchase_order", "bank_reconciliation"]
SCALE_FLOOR = 0.1   


def slog(x):
    """keeps the sign, squeezes huge amounts."""
    x = np.asarray(x, dtype=float)
    return np.sign(x) * np.log1p(np.abs(x))


def safe_div(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    ok = np.abs(b) > 1e-9
    return np.where(ok, a / np.where(ok, b, 1.0), 0.0)


def clean(df: pd.DataFrame) -> pd.DataFrame:

    df = df.copy()
    for c in AMOUNT_COLS + OTHER_COLS + OPTIONAL_NUMERIC:
        if c in df:
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", "", regex=False), errors="coerce")
    for c in [c for c in df.columns if c.startswith("gap_")]:      # ready-made "expected vs actual" columns
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in df.select_dtypes(include=[np.number]).columns:
        df[c] = df[c].replace([np.inf, -np.inf], np.nan)
    if "doc_type" in df:
        df["doc_type"] = df["doc_type"].astype(str).str.strip().str.lower()
    return df


def make_features(df: pd.DataFrame) -> pd.DataFrame:

    f = pd.DataFrame(index=df.index)
    for c in AMOUNT_COLS:
        if c in df:
            f["log_" + c] = slog(df[c])
    for c in OTHER_COLS:
        if c in df:
            f[c] = slog(df[c])

    if {"tax", "subtotal"} <= set(df):
        f["tax_rate"] = np.clip(safe_div(df["tax"], df["subtotal"]), -5, 5)
    if {"payment", "total"} <= set(df):
        f["paid_ratio"] = np.clip(safe_div(df["payment"], df["total"]), -10, 10)
    if {"balance", "total"} <= set(df):
        f["balance_ratio"] = np.clip(safe_div(df["balance"], df["total"]), -10, 10)
    if {"total", "subtotal", "tax"} <= set(df):
        discount = df["discount"].fillna(0.0) if "discount" in df else 0.0
        f["gap_total"] = slog(df["total"] - (df["subtotal"] - discount + df["tax"]))
    if {"balance", "total", "payment"} <= set(df):
        f["gap_balance"] = slog(df["balance"] - (df["total"] - df["payment"]))
    if {"discount_amount", "subtotal"} <= set(df):
        f["discount_ratio"] = np.clip(safe_div(df["discount_amount"].fillna(0.0), df["subtotal"] + df["discount_amount"].fillna(0.0)), 0, 1)
    for c in [c for c in df.columns if c.startswith("gap_")]:   # columns made by build_dataset.py
        if c not in f:
            f[c] = slog(df[c])
    if "doc_type" in df:
        for k in DOC_TYPES:
            f["is_" + k] = (df["doc_type"] == k).astype(float)
    return f.replace([np.inf, -np.inf], np.nan)


def fit_scaler(X):
    """Fit on TRAINING data only. The std is floored so features that are almost
    constant on correct records (the gaps) do not blow up into huge numbers."""
    from sklearn.preprocessing import StandardScaler
    sc = StandardScaler().fit(X)
    sc.scale_ = np.maximum(sc.scale_, SCALE_FLOOR)
    return sc


def transform(df: pd.DataFrame, feature_names, medians, scaler) -> np.ndarray:
    """The full pipeline for NEW data (used by the API): clean, features, fill, scale."""
    f = make_features(clean(df)).reindex(columns=feature_names)
    f = f.fillna(pd.Series(medians)).fillna(0.0)
    return scaler.transform(f)