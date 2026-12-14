import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler


SCALE_FLOOR = 0.1


def signed_log(values):
    values = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)
    return np.sign(values) * np.log1p(np.abs(values))


def make_features(records):
    features = pd.DataFrame(index=records.index)
    for column in ("subtotal", "tax", "total", "payment", "balance", "unit_price"):
        features[f"log_{column}"] = signed_log(records[column])

    for column in ("quantity", "payment_delay_days", "num_line_items"):
        features[column] = signed_log(records[column])

    for name, numerator, denominator in (
        ("tax_rate", "tax", "subtotal"),
        ("paid_ratio", "payment", "total"),
        ("balance_ratio", "balance", "total"),
    ):
        top = pd.to_numeric(records[numerator], errors="coerce").to_numpy(dtype=float)
        bottom = pd.to_numeric(records[denominator], errors="coerce").to_numpy(dtype=float)
        ratio = np.full(len(records), np.nan, dtype=float)
        valid = np.isfinite(top) & np.isfinite(bottom) & (np.abs(bottom) > 1e-9)
        ratio[valid] = top[valid] / bottom[valid]
        features[name] = np.clip(ratio, -10, 10)

    for column in (
        "total_gap",
        "line_sum_gap",
        "line_calc_gap",
        "days_after_invoice",
        "same_amount_count",
        "supplier_invoice_count",
    ):
        features[column] = signed_log(records[column])
    for column in (
        "price_ratio",
        "qty_ratio",
        "is_sunday",
        "po_missing",
        "tax_id_invalid",
        "account_changed",
        "invoice_found",
        "customer_mismatch",
        "is_cash",
        "bad_vat_rate",
        "has_negative",
    ):
        features[column] = pd.to_numeric(records[column], errors="coerce")

    for document_type in ("sales_invoice", "supplier_invoice", "payment_receipt"):
        features[f"is_{document_type}"] = (
            records["doc_type"] == document_type
        ).astype(float)
    return features.replace([np.inf, -np.inf], np.nan)


def fit_scaler(values):
    scaler = StandardScaler().fit(values)
    scaler.scale_ = np.maximum(scaler.scale_, SCALE_FLOOR)
    return scaler
