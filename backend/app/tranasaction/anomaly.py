import json
import os
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
from torch import nn

from ml import feature_engineering


BASE_DIR = Path(__file__).resolve().parents[2]
PROCESSED_DIR = Path(
    os.getenv("ML_PROCESSED_DIR", str(BASE_DIR / "ml" / "processed_realistic"))
)
MODEL_DIR = Path(
    os.getenv(
        "AUTOENCODER_MODEL_DIR",
        str(BASE_DIR / "models" / "realistic_doc_type_autoencoder"),
    )
)
LOF_MODEL_DIR = Path(
    os.getenv(
        "LOF_MODEL_DIR",
        str(BASE_DIR / "models" / "realistic_doc_type_lof_no_bank"),
    )
)
DOC_TYPE_MAP = {
    "sales_invoice": "sales_invoice",
    "purchase_invoice": "supplier_invoice",
    "supplier_invoice": "supplier_invoice",
    "payment_receipt": "payment_receipt",
}
_preprocessing = None
_autoencoders = {}
_lof_models = {}


class Autoencoder(nn.Module):
    def __init__(self, n_in, hidden, bottleneck, dropout):
        super().__init__()
        self.dropout = dropout
        self.encoder = nn.Sequential(
            nn.Linear(n_in, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 8),
            nn.ReLU(),
            nn.Linear(8, bottleneck),
        )
        self.decoder = nn.Sequential(
            nn.Linear(bottleneck, 8),
            nn.ReLU(),
            nn.Linear(8, hidden),
            nn.ReLU(),
            nn.Linear(hidden, n_in),
        )

    def forward(self, values):
        code = nn.functional.dropout(self.encoder(values), self.dropout, self.training)
        return self.decoder(code)


def model_type_for(doc_type):
    return DOC_TYPE_MAP.get(doc_type)


def model_config(doc_type, model="autoencoder"):
    model_type = model_type_for(doc_type)
    if model_type is None:
        raise ValueError(f"No anomaly model is available for document type: {doc_type}")
    model_dir = MODEL_DIR if model == "autoencoder" else LOF_MODEL_DIR
    path = model_dir / f"{model_type}_config.json"
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def _load_preprocessing():
    global _preprocessing
    if _preprocessing is None:
        config_path = PROCESSED_DIR / "preprocess_config.json"
        with config_path.open(encoding="utf-8") as file:
            config = json.load(file)
        scaler = joblib.load(PROCESSED_DIR / "scaler.joblib")
        if scaler.n_features_in_ != len(config["features"]):
            raise ValueError("Preprocessing scaler does not match its feature configuration.")
        _preprocessing = {"config": config, "scaler": scaler}
    return _preprocessing


def _load_autoencoder(model_type):
    if model_type not in _autoencoders:
        config_path = MODEL_DIR / f"{model_type}_config.json"
        weights_path = MODEL_DIR / f"{model_type}_autoencoder.pt"
        with config_path.open(encoding="utf-8") as file:
            config = json.load(file)
        model = Autoencoder(
            config["n_in"],
            config["hidden"],
            config["bottleneck"],
            config["dropout"],
        )
        model.load_state_dict(torch.load(weights_path, map_location="cpu"))
        model.eval()
        _autoencoders[model_type] = {"config": config, "model": model}
    return _autoencoders[model_type]


def _load_lof(model_type):
    if model_type not in _lof_models:
        config_path = LOF_MODEL_DIR / f"{model_type}_config.json"
        model_path = LOF_MODEL_DIR / f"{model_type}_lof.joblib"
        with config_path.open(encoding="utf-8") as file:
            config = json.load(file)
        _lof_models[model_type] = {
            "config": config,
            "model": joblib.load(model_path),
        }
    return _lof_models[model_type]


def _number(value):
    if value is None:
        return np.nan
    number = pd.to_numeric(value, errors="coerce")
    return float(number) if pd.notna(number) else np.nan


def _record_for(doc_type, data):
    model_type = model_type_for(doc_type)
    if model_type is None:
        return None

    data = data or {}
    date = pd.to_datetime(data.get("date"), errors="coerce")
    record = {
        "doc_type": model_type,
        "subtotal": np.nan,
        "tax": np.nan,
        "total": np.nan,
        "payment": np.nan,
        "balance": np.nan,
        "unit_price": np.nan,
        "quantity": np.nan,
        "payment_delay_days": np.nan,
        "num_line_items": np.nan,
        "total_gap": 0.0,
        "line_sum_gap": 0.0,
        "line_calc_gap": 0.0,
        "days_after_invoice": np.nan,
        "same_amount_count": np.nan,
        "supplier_invoice_count": np.nan,
        "price_ratio": np.nan,
        "qty_ratio": np.nan,
        "is_sunday": float(date.weekday() == 6) if pd.notna(date) else np.nan,
        "po_missing": np.nan,
        "tax_id_invalid": np.nan,
        "account_changed": np.nan,
        "invoice_found": np.nan,
        "customer_mismatch": np.nan,
        "is_cash": np.nan,
        "bad_vat_rate": np.nan,
        "has_negative": 0.0,
    }

    if model_type in ("sales_invoice", "supplier_invoice"):
        subtotal = _number(data.get("subtotal"))
        tax = _number(data.get("tax"))
        total = _number(data.get("total"))
        items = [item for item in data.get("line_items", []) if isinstance(item, dict)]
        quantities = [_number(item.get("qty")) for item in items]
        prices = [_number(item.get("unit_price")) for item in items]
        amounts = [_number(item.get("amount")) for item in items]

        record.update(
            subtotal=subtotal,
            tax=tax,
            total=total,
            quantity=sum(value for value in quantities if np.isfinite(value))
            if any(np.isfinite(value) for value in quantities)
            else np.nan,
            unit_price=float(np.mean([value for value in prices if np.isfinite(value)]))
            if any(np.isfinite(value) for value in prices)
            else np.nan,
            num_line_items=len(items),
            total_gap=total - subtotal - tax
            if np.isfinite(total) and np.isfinite(subtotal) and np.isfinite(tax)
            else 0.0,
            line_sum_gap=total - sum(value for value in amounts if np.isfinite(value))
            if np.isfinite(total)
            else 0.0,
            line_calc_gap=max(
                (
                    abs(amount - quantity * price)
                    for amount, quantity, price in zip(amounts, quantities, prices)
                    if np.isfinite(amount) and np.isfinite(quantity) and np.isfinite(price)
                ),
                default=0.0,
            ),
            has_negative=float(
                (np.isfinite(total) and total < 0)
                or any(np.isfinite(value) and value < 0 for value in quantities + amounts)
            ),
        )
    else:
        payment = _number(data.get("total"))
        record.update(
            payment=payment,
            unit_price=payment,
            quantity=1.0,
            num_line_items=1.0,
            has_negative=float(np.isfinite(payment) and payment < 0),
        )
    return record


def _scaled_features(model_type, record):
    preprocessing = _load_preprocessing()
    config = preprocessing["config"]
    feature_names = config["features"]
    features = feature_engineering.make_features(pd.DataFrame([record]))
    missing = [name for name in feature_names if name not in features.columns]
    if missing:
        raise ValueError(f"Runtime feature generation is missing: {', '.join(missing)}")

    row = features.reindex(columns=feature_names)
    medians = config.get("medians_by_doc_type", {}).get(model_type, {})
    if not medians:
        medians = config["medians"]
    row = row.fillna(pd.Series(medians)).fillna(pd.Series(config["medians"])).fillna(0.0)
    return preprocessing["scaler"].transform(row)


def score_transaction(transaction, data):
    model_type = model_type_for(transaction.doc_type)
    if model_type is None:
        return None

    record = _record_for(transaction.doc_type, data)
    values = _scaled_features(model_type, record)
    autoencoder = _load_autoencoder(model_type)
    if values.shape[1] != autoencoder["config"]["n_in"]:
        raise ValueError(f"Feature count does not match the {model_type} model.")
    with torch.no_grad():
        tensor = torch.as_tensor(values, dtype=torch.float32)
        ae_score = float(
            ((tensor - autoencoder["model"](tensor)) ** 2).mean(dim=1).item()
        )

    lof = _load_lof(model_type)
    lof_score = float(-lof["model"].score_samples(values)[0])
    ae_threshold = float(autoencoder["config"]["threshold"])
    lof_threshold = float(lof["config"]["threshold"])
    ae_flag = ae_score > ae_threshold
    lof_flag = lof_score > lof_threshold
    transaction.ae_score = ae_score
    transaction.lof_score = lof_score
    transaction.anomaly = ae_flag or lof_flag
    return {
        "ae_score": ae_score,
        "ae_flag": ae_flag,
        "ae_threshold": ae_threshold,
        "lof_score": lof_score,
        "lof_flag": lof_flag,
        "lof_threshold": lof_threshold,
        "anomaly": transaction.anomaly,
        "model_doc_type": model_type,
    }


def model_info():
    preprocessing = _load_preprocessing()["config"]
    models = {}
    for model_type in DOC_TYPE_MAP.values():
        if model_type not in models:
            config = model_config(model_type)
            lof_config = model_config(model_type, "lof")
            models[model_type] = {
                "autoencoder": {
                    "threshold": config["threshold"],
                    "train_rows": config["train_rows"],
                    "validation_metrics": config["validation_metrics"],
                },
                "lof": {
                    "threshold": lof_config["threshold"],
                    "train_rows": lof_config["train_rows"],
                    "validation_metrics": lof_config["validation_metrics"],
                },
            }
    return {
        "features": preprocessing["features"],
        "train_rows": preprocessing["train_rows"],
        "models": models,
    }


def threshold_for(doc_type, model="autoencoder"):
    return float(model_config(doc_type, model)["threshold"])
