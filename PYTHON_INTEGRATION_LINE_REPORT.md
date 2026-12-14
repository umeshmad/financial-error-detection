# Python Integration Line Report

## Scope and notation

This report covers only the Python and frontend edits introduced for the integration work in this session. It does **not** describe pre-existing edits in the worktree, model binaries, or deleted training artifacts.

For each file, removed source lines use `-` and added source lines use `+`. For a fully added or replaced Python file, the complete resulting source is shown without diff prefixes so it remains copyable.

The current Git diff contains other changes that predate this integration. Do not treat those changes as authored or explained by this report.

## `backend/app/main.py`

**Why:** Existing databases are not altered by SQLAlchemy `create_all`. The new LOF score therefore needs a startup migration for databases whose `transactions` table already exists.

### Import change

```diff
-from sqlalchemy import text
+from sqlalchemy import inspect, text
```

`inspect` is used to check the existing table schema; `text` continues to execute SQL statements.

### Startup migration

```diff
 async def lifespan(app: FastAPI):
     Base.metadata.create_all(bind=engine)   # creates missing tables
+    columns = {column["name"] for column in inspect(engine).get_columns("transactions")}
+    if "lof_score" not in columns:
+        with engine.begin() as connection:
+            connection.execute(text("ALTER TABLE transactions ADD COLUMN lof_score FLOAT"))
     yield
```

The check makes the migration idempotent: it adds `lof_score` only when absent, and the engine transaction commits the schema change.

### Legacy document filename migration

```diff
+    document_columns = {column["name"] for column in inspect(engine).get_columns("Document")}
+    if "filename" not in document_columns:
+        with engine.begin() as connection:
+            connection.execute(text("ALTER TABLE `Document` ADD COLUMN filename VARCHAR(255) NULL"))
+            documents = connection.execute(
+                text("SELECT id, stored_path FROM `Document`")
+            ).all()
+            for document_id, stored_path in documents:
+                filename = (stored_path or "").replace("\\", "/").rsplit("/", 1)[-1]
+                connection.execute(
+                    text("UPDATE `Document` SET filename = :filename WHERE id = :id"),
+                    {"filename": filename, "id": document_id},
+                )
```

The upload endpoint already writes the original filename to each `Document` row, but an existing database may not have that ORM column because `create_all` does not update existing tables. This idempotent migration adds a nullable column only when needed and backfills old rows from the final component of `stored_path`, handling either Windows or POSIX separators.

## `backend/app/models.py`

**Why:** Store each transaction's LOF result separately from its autoencoder result.

```diff
     ae_score: Mapped[Optional[float]] = mapped_column(Float)
+    lof_score: Mapped[Optional[float]] = mapped_column(Float)
     anomaly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
```

## `backend/ml/feature_engineering.py`

**Why:** This is a new shared module. Preprocessing and live scoring must produce the same 32 features in the same order and use the same signed-log, ratio, and scaling behavior.

### Complete added file

```python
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
```

The `make_features` body was moved out of `preprocess.py` rather than independently reimplemented for the API, preventing the two feature definitions from drifting. `fit_scaler` preserves the scaler behavior needed by preprocessing.

## `backend/ml/preprocess.py`

**Why:** The preprocessing script still imported the deleted legacy `features.py`. It now imports the shared implementation from `feature_engineering.py`, with an import form that works both when executed as a script and imported as a package.

### Import replacement

```diff
-import features as ft
+if __package__:
+    from .feature_engineering import SCALE_FLOOR, fit_scaler, make_features
+else:
+    from feature_engineering import SCALE_FLOOR, fit_scaler, make_features
```

### Removed duplicated feature functions

The following old definitions were removed from `preprocess.py`; their exact implementations now live in `feature_engineering.py` above:

```diff
-def signed_log(values):
-    values = pd.to_numeric(values, errors="coerce").to_numpy(dtype=float)
-    return np.sign(values) * np.log1p(np.abs(values))
-
-
-def make_features(records):
-    features = pd.DataFrame(index=records.index)
-    for column in ("subtotal", "tax", "total", "payment", "balance", "unit_price"):
-        features[f"log_{column}"] = signed_log(records[column])
-
-    for column in ("quantity", "payment_delay_days", "num_line_items"):
-        features[column] = signed_log(records[column])
-
-    for name, numerator, denominator in (
-        ("tax_rate", "tax", "subtotal"),
-        ("paid_ratio", "payment", "total"),
-        ("balance_ratio", "balance", "total"),
-    ):
-        top = pd.to_numeric(records[numerator], errors="coerce").to_numpy(dtype=float)
-        bottom = pd.to_numeric(records[denominator], errors="coerce").to_numpy(dtype=float)
-        ratio = np.full(len(records), np.nan, dtype=float)
-        valid = np.isfinite(top) & np.isfinite(bottom) & (np.abs(bottom) > 1e-9)
-        ratio[valid] = top[valid] / bottom[valid]
-        features[name] = np.clip(ratio, -10, 10)
-
-    for column in ("total_gap", "line_sum_gap", "line_calc_gap", "days_after_invoice",
-                   "same_amount_count", "supplier_invoice_count"):
-        features[column] = signed_log(records[column])
-    for column in ("price_ratio", "qty_ratio", "is_sunday", "po_missing", "tax_id_invalid",
-                   "account_changed", "invoice_found", "customer_mismatch", "is_cash", "bad_vat_rate", "has_negative"):
-        features[column] = pd.to_numeric(records[column], errors="coerce")
-
-    for document_type in DOCUMENT_TYPES:
-        features[f"is_{document_type}"] = (records["doc_type"] == document_type).astype(float)
-    return features.replace([np.inf, -np.inf], np.nan)
```

### Scaler and constant change

```diff
-    scaler = ft.fit_scaler(feature_frame.loc[train_mask])
+    scaler = fit_scaler(feature_frame.loc[train_mask])
```

```diff
-    # ft.fit_scaler floors the std at SCALE_FLOOR, but sklearn already sets the std of a column that is
-    # constant in training to 1.0 BEFORE that floor, so the floor never applies to it. A check that never
-    # fires on clean data (is_sunday, tax_id_invalid, account_changed, ...) would then only reach z = 1 when it
-    # fires and be lost among the other features. Use the real training std so the floor really works (z = 10).
+    # Use the training-data standard deviation so the scale floor also applies to constant features.
     train_std = feature_frame.loc[train_mask].to_numpy(dtype=float).std(axis=0)
-    scaler.scale_ = np.maximum(train_std, ft.SCALE_FLOOR)
+    scaler.scale_ = np.maximum(train_std, SCALE_FLOOR)
```

The existing recomputation of `train_std` is retained; only its reference to the removed `ft` alias changed. The `scale_floor` metadata also uses the shared constant:

```diff
-        "scale_floor": ft.SCALE_FLOOR,
+        "scale_floor": SCALE_FLOOR,
```

## `backend/app/tranasaction/anomaly.py`

**Why:** The old runtime loaded one autoencoder and expected the legacy feature module. The new runtime loads the realistic per-document-type autoencoder and LOF models, builds the shared feature schema from extracted data, and applies the selected OR flagging policy.

### Removed runtime

The following complete pre-integration file was removed:

```diff
-import json
-from pathlib import Path
-import os
-import joblib
-import pandas as pd
-from ml import features
-from .checks import INVOICE_TYPES
-
-MODEL_DIR=Path(os.getenv("MODEL_DIR","models"))
-DOC_TYPE_MAP = {"purchase_invoice": "supplier_invoice"}
-_cache={}
-
-def load():
-    if _cache:
-        return _cache
-    import torch
-    from torch import nn
-
-    config = json.loads((MODEL_DIR / "config.json").read_text())
-
-    class Autoencoder(nn.Module):
-        def __init__(self,n_in,hidden,bottleneck):
-            super().__init__()
-            self.encoder=nn.Sequential(nn.Linear(n_in,hidden),
-                                       nn.ReLU(),
-                                       nn.Linear(hidden,8),
-                                       nn.ReLU(),
-                                       nn.Linear(8,bottleneck))
-            self.decoder=nn.Sequential(nn.Linear(bottleneck,8),
-                                       nn.ReLU(),
-                                       nn.Linear(8,hidden),
-                                       nn.ReLU(),
-                                       nn.Linear(hidden,n_in))
-
-        def forward(self,x):
-            return self.decoder(self.encoder(x))
-
-    ae=Autoencoder(config["n_in"],
-                   config["hidden"],
-                   config["bottleneck"])
-
-    ae.load_state_dict(torch.load(MODEL_DIR/"autoencoder.pt",map_location="cpu"))
-    ae.eval()
-    def ae_error(X):
-        with torch.no_grad():
-            x=torch.tensor(X,dtype=torch.float32)
-            return((x-ae(x))**2).mean(dim=1).cpu().numpy()
-    _cache.update(
-        config=config,
-        ae_error=ae_error,
-        scaler=joblib.load(MODEL_DIR/"scaler.joblib"))
-    return _cache
-
-def model_input(doc_type,data):
-    if doc_type in INVOICE_TYPES:
-        items=data.get("lines",[])
-        return {"doc_type": DOC_TYPE_MAP.get(doc_type, doc_type), "subtotal": data.get("subtotal"),
-                "tax": data.get("tax"), "total": data.get("total"), "num_line_items": len(items),
-                "quantity": sum(i["qty"] or 0 for i in items) if items else None,
-                "unit_price": items[0]["unit_price"] if items else None}
-    if doc_type=="bank_statement":
-        return {"doc_type": "bank_statement", "balance": data.get("closing_balance"),
-                "num_line_items": len(data.get("transactions", []))}
-    return None
-
-def score(rows):
-    m = load()
-    config = m["config"]
-    X = features.transform(pd.DataFrame(rows), config["features"], config["medians"], m["scaler"])
-    ae_scores = m["ae_error"](X)
-    results = []
-    for score in ae_scores:
-        results.append({"ae_score": float(score),
-                        "ae_flag": bool(score > config["autoencoder_threshold"])})
-    return results
-def score_transaction(transaction, data):
-    row = model_input(transaction.doc_type, data)
-    if row is None:
-        return
-    result = score([row])[0]
-    transaction.ae_score = result["ae_score"]
-    transaction.anomaly = result["ae_flag"]
```

### Complete replacement source

Every line below was added as the replacement runtime:

```python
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
```

The replacement introduces per-type model caches, uses the training medians for unavailable extracted fields, validates feature dimensions, and persists both scores. The OR expression implements the selected decision policy.

## `backend/app/tranasaction/anomalies.py`

**Why:** The anomaly endpoints previously read one global autoencoder config and score. They now use each document type's separate thresholds and expose both model signals.

### Import change

```diff
-import json
 from fastapi import APIRouter, Depends, HTTPException, Query
-from sqlalchemy import func, select
+from sqlalchemy import func, or_, select
```

### Response row change

```diff
-def to_anomaly_row(t, config):
+def to_anomaly_row(t):
     flagged_by = []
-    if t.ae_score is not None and t.ae_score > config["autoencoder_threshold"]:
+    ae_threshold = anomaly.threshold_for(t.doc_type)
+    lof_threshold = anomaly.threshold_for(t.doc_type, "lof")
+    if t.ae_score is not None and t.ae_score > ae_threshold:
         flagged_by.append("autoencoder")
-    return {**to_row(t), "ae_score": t.ae_score, "flagged_by": flagged_by,
-            "severity": round(t.ae_score / config["autoencoder_threshold"], 2) if t.ae_score else None}
+    if t.lof_score is not None and t.lof_score > lof_threshold:
+        flagged_by.append("lof")
+    severity = max(
+        (score / threshold for score, threshold in (
+            (t.ae_score, ae_threshold),
+            (t.lof_score, lof_threshold),
+        ) if score is not None),
+        default=None,
+    )
+    return {**to_row(t), "ae_score": t.ae_score, "lof_score": t.lof_score,
+            "flagged_by": flagged_by,
+            "severity": round(severity, 2) if severity is not None else None}
```

`flagged_by` now states which model(s) crossed their own threshold. Severity is the larger score-to-threshold ratio.

### Model metadata configuration

```diff
-def read_config():
-    try:
-        return json.loads((anomaly.MODEL_DIR / "config.json").read_text())
-    except FileNotFoundError:
-        raise HTTPException(503, "Model files not found in the models folder")
 @router.get("/model")
 def model_info():
-    config = read_config()
-    info = {k: config[k] for k in ("percentile", "autoencoder_threshold", "train_rows", "features")}
-    metrics_file = anomaly.MODEL_DIR / "metrics.json"
-    info["metrics"] = json.loads(metrics_file.read_text()) if metrics_file.exists() else None
-    return info
+    try:
+        return anomaly.model_info()
+    except FileNotFoundError as error:
+        raise HTTPException(503, "Model files not found in the configured model folders") from error
```

`GET /api/anomalies/model` now reports the type-specific AE and LOF configurations. Missing trained files produce an explicit 503 response.

### Listing and rescanning

```diff
 def list_anomalies(...):
-    config = read_config()
+    try:
+        anomaly.model_info()
+    except FileNotFoundError as error:
+        raise HTTPException(503, "Model files not found in the configured model folders") from error
     ...
-    return {"items": [to_anomaly_row(t, config) for t in rows], "total": total, "page": page}
+    return {"items": [to_anomaly_row(t) for t in rows], "total": total, "page": page}
```

The explicit model availability check prevents list requests from appearing valid when required model artifacts are missing.

```diff
 def scan(rescore_all: bool = False, db: Session = Depends(get_db)):
-    # Scores transactions that have no score yet (or all of them). Useful for rows uploaded before the model was added.
+    # Fill either missing model score, or rescore all transactions when requested.
-    query = select(T) if rescore_all else select(T).where(T.ae_score.is_(None))
+    query = (
+        select(T)
+        if rescore_all
+        else select(T).where(or_(T.ae_score.is_(None), T.lof_score.is_(None)))
+    )
```

The scan now includes older transactions that have an autoencoder score but no LOF score, so existing records can be populated with both signals.
The updated comment describes both model scores rather than only the original autoencoder score.

## Frontend integration changes

The snippets below list the functional frontend additions and replacements introduced in this session. Existing page layout and unchanged JSX are omitted. Pre-existing frontend edits, including the login page, are not attributed to this integration.

## `frontend/src/api.ts`

**Why:** Allow API consumers to use the configured API base URL and provide a shared authenticated file-download helper.

```diff
-const BASE=import.meta.env.VITE_API_URL ?? 'http://localhost:8500'
+export const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8500'
```

The rest of the existing `api()` behavior was retained; its formatting was normalized while adding the download helper.

### Complete added helper

```typescript
export async function downloadApi(path: string, filename: string): Promise<void> {
  const headers = new Headers()
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${BASE}${path}`, { headers })
  if (!response.ok) throw new Error('Download failed')

  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}
```

The helper sends the current bearer token, requests the backend file, and triggers a browser download.

## `frontend/src/dashboard.tsx`

**Why:** Replace sample KPI counts with the live dashboard summary endpoint.

### Imports, state, and request

```diff
-import { useEffect, useRef } from 'react'
+import { useEffect, useRef, useState } from 'react'
+import { api } from './api'
```

```diff
 export default function FinsightAiExecutiveDashboardFinalDesignSystem() {
+  const [summary, setSummary] = useState({
+    transactions: 0,
+    documents: 0,
+    valid: 0,
+    review: 0,
+    calc_error: 0,
+    approved: 0,
+    anomalies: 0,
+  })
+
+  useEffect(() => {
+    api<typeof summary>('/api/dashboard/summary')
+      .then(setSummary)
+      .catch((error) => console.error(error))
+  }, [])
+
   return (
```

### KPI replacements

```diff
-                        12,486
+                        {summary.transactions.toLocaleString()}
```

```diff
-                        500
+                        {summary.documents.toLocaleString()}
```

```diff
-                        214
+                        {summary.calc_error.toLocaleString()}
```

```diff
-                      327 Flags
+                      {summary.anomalies.toLocaleString()} Flags
```

```diff
-                        327
+                        {summary.anomalies.toLocaleString()}
```

Each replacement uses the corresponding backend summary field and formats counts for display.

## `frontend/src/Transaction.tsx`

**Why:** Load the transaction summary endpoint and show live total, valid, review, and calculation-error counts and percentages.

### Imports, type, state, and request

```diff
+import { useEffect, useState } from 'react'
 import { AlertTriangle, Bell, ChevronDown, FileCheck2, HelpCircle, LayoutDashboard, LayoutGrid, LogOut, Receipt, Search, Settings, UploadCloud } from 'lucide-react'
+import { api } from './api'
+
+type TransactionSummary = {
+  total: number
+  valid: { count: number; pct: number }
+  review: { count: number; pct: number }
+  calc_error: { count: number; pct: number }
+}
 
 export default function FinsightAiTransactionsFinancialValidationExecutivePrecision() {
+  const [summary, setSummary] = useState<TransactionSummary | null>(null)
+
+  useEffect(() => {
+    api<TransactionSummary>('/api/transactions/summary')
+      .then(setSummary)
+      .catch((reason) => console.error(reason))
+  }, [])
+
   return (
```

### Summary-card replacements

```diff
-                        12,486
+                        {summary?.total.toLocaleString() ?? '...'}
```

```diff
-                        11,900
+                        {summary?.valid.count.toLocaleString() ?? '...'}
-                        95.3%
+                        {summary?.valid.pct ?? 0}%
```

```diff
-                        372
+                        {summary?.review.count.toLocaleString() ?? '...'}
-                        3.0%
+                        {summary?.review.pct ?? 0}%
```

```diff
-                        214
+                        {summary?.calc_error.count.toLocaleString() ?? '...'}
-                        1.7%
+                        {summary?.calc_error.pct ?? 0}%
```

The ellipsis indicates data is loading; percentages now come from the API rather than static text.

## `frontend/src/anomaly_detection.tsx`

**Why:** Replace the static flagged/scanned invoice KPI with live anomaly summary data.

### Imports, type, state, and request

```diff
+import { useEffect, useState } from 'react'
 import { AlertTriangle, Bell, ChevronDown, FileCheck2, HelpCircle, LayoutDashboard, LayoutGrid, LogOut, Receipt, Search, Settings, UploadCloud } from 'lucide-react'
+import { api } from './api'
+
+type AnomalySummary = {
+  scanned: number
+  flagged: number
+  flag_rate_pct: number
+}
 
 export default function FinsightAiAnomalyDetectionInvestigationExecutivePro() {
+  const [summary, setSummary] = useState<AnomalySummary>({ scanned: 0, flagged: 0, flag_rate_pct: 0 })
+  useEffect(() => {
+    api<AnomalySummary>('/api/anomalies/summary')
+      .then(setSummary)
+      .catch((error) => console.error(error))
+  }, [])
+
   return (
```

### KPI replacements

```diff
-                    327
+                    {summary.flagged.toLocaleString()}
-                    Across 12,580 invoices
+                    Across {summary.scanned.toLocaleString()} scanned invoices
```

The page now displays the backend's flagged and scanned counts instead of the design-time sample values.

## `frontend/src/upload_documnet.tsx`

**Why:** Send selected or dropped PDFs to the backend upload route, carry the selected classification, and show each upload's result or error.

### Imports and result type

```diff
-import { useEffect, type MouseEvent } from 'react'
+import { useEffect, useState, type MouseEvent } from 'react'
+import { api } from './api'
+
+type UploadResult = {
+  filename: string
+  status: string
+  document_type?: string
+  txn_id?: string
+  error?: string
+}
```

### Upload state and request function

```typescript
  const [uploadResults, setUploadResults] = useState<UploadResult[]>([])
  const [uploadError, setUploadError] = useState('')
  const [uploading, setUploading] = useState(false)

  async function uploadFiles(files: FileList) {
    if (!files.length) return
    const form = new FormData()
    Array.from(files).forEach((file) => form.append('files', file))
    const selectedType = (document.getElementById('default-classification') as HTMLSelectElement | null)?.value
    if (selectedType && selectedType !== 'auto') form.append('document_type', selectedType)

    setUploading(true)
    setUploadError('')
    try {
      const results = await api<UploadResult[]>('/api/documents/upload', { method: 'POST', body: form })
      setUploadResults(results)
    } catch (error) {
      setUploadError(error instanceof Error ? error.message : 'Upload failed')
    } finally {
      setUploading(false)
    }
  }
```

The `FormData` field names match the backend `files` and optional `document_type` form fields. `api()` leaves the browser-generated multipart content type intact.

### Drop and file-input handler replacements

```diff
     const handleDrop = (event: DragEvent) => {
       clearDropArea(event)
-      const count = event.dataTransfer?.files.length ?? 0
-      if (count > 0) window.alert(`Received ${count} document(s) for ingestion into FinSight AI pipeline.`)
+      if (event.dataTransfer?.files.length) void uploadFiles(event.dataTransfer.files)
     }
     const handleFileSelection = () => {
-      const count = fileInput.files?.length ?? 0
-      if (count > 0) window.alert(`Selected ${count} file(s) for queue processing.`)
+      if (fileInput.files?.length) void uploadFiles(fileInput.files)
     }
```

The former alert-only behavior is replaced with the actual upload action.

### Classification values

```diff
-<option value="sales_inv">
+<option value="sales_invoice">
```

```diff
-<option value="purch_inv">
+<option value="purchase_invoice">
```

```diff
-<option value="payment_rec">
+<option value="payment_receipt">
```

The values now match the document types accepted by the backend.

### Upload status and result output

```tsx
                  {(uploading || uploadError || uploadResults.length > 0) && (
                    <div className="bg-card-surface rounded-card border border-border-hairline p-4 text-xs">
                      {uploading && <p className="text-accent-cobalt font-semibold">Processing documents...</p>}
                      {uploadError && <p className="text-sem-critical font-semibold">{uploadError}</p>}
                      {uploadResults.map((result) => (
                        <div className="flex items-center justify-between border-t border-border-hairline first:border-0 py-2" key={result.filename}>
                          <span className="font-medium">{result.filename}</span>
                          <span className="text-text-muted">
                            {result.status === 'failed' ? result.error : `${result.document_type ?? 'processed'} · ${result.txn_id ?? result.status}`}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
```

This block reports progress, request errors, and per-file backend results without replacing the existing page layout.

## `frontend/src/financial_reports.tsx`

**Why:** Connect the existing export buttons to the backend CSV endpoints.

```diff
-<button className="h-9 px-3.5 ... " type="button">
+<button onClick={() => void downloadApi('/api/reports/export', 'transaction_register.csv').catch(console.error)} className="h-9 px-3.5 ... " type="button">
```

This exports the transaction register.

```diff
-<button className="h-9 px-4 ... " type="button">
+<button onClick={() => void downloadApi('/api/reports/generate', 'financial_report.csv').catch(console.error)} className="h-9 px-4 ... " type="button">
```

This generates and downloads the financial report. The existing button styling and labels are unchanged.

## Validation carried out

- Frontend production build (`npm run build`) passed after the frontend API connections were added.
- Python compilation passed for the backend and ML modules.
- Smoke tests loaded and scored all three per-document-type AE/LOF pairs and verified the OR flag.
- A startup test verified that an existing SQLite `transactions` table receives `lof_score`.
- A startup test verified that an existing SQLite `Document` table receives `filename` and that an old stored path is backfilled to its basename.
- The running Docker database has the `Document.filename` column with no rows left NULL after migration, and `/health` returned `{"status":"ok"}` on port 8500.

## Follow-up: removing prototype data and showing upload phases

The original front-end screens contained hard-coded company names, transaction/report IDs, sample invoices, fabricated progress percentages, and simulated login actions. Those screens were replaced with views backed by the existing dashboard, transaction, anomaly, and report APIs. The shared navigation now loads the signed-in user's name and email from `/api/auth/me`.

The upload screen now shows the actual response for each file: extraction, validation, anomaly-scoring, and transaction-save phase statuses; validation findings; model scores when available; and a link to the saved transaction. The upload endpoint returns those phase results and logs known model-scoring failures rather than silently printing them. A transaction whose arithmetic checks fail remains visible with its real `calc_error` status and findings.

Existing user uploads and synthetic model-training assets were retained. The model assets and preprocessing configuration are required for live anomaly scoring; no database rows or training files were deleted.

Follow-up validation:

- Frontend ESLint and production build passed after the screen changes.
- Backend Python compilation and Pylance syntax diagnostics passed.
- A temporary SQLite upload test processed an in-memory PDF through extraction, validation, both anomaly models, and transaction save; the temporary database and file were removed afterward.
- The live database aggregate showed that the existing uploaded transaction has both anomaly scores and status `calc_error`; it had reached model scoring and needs validation review.
