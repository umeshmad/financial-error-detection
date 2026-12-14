import argparse
import json
import random
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset


DOCUMENT_TYPES = (
    "sales_invoice",
    "supplier_invoice",
    "payment_receipt",
)
BATCH_SIZE = 64
LEARNING_RATE = 1e-3
PATIENCE = 20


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


def document_types_from_features(values, feature_names, scaler):
    indices = []
    for document_type in DOCUMENT_TYPES:
        feature_name = f"is_{document_type}"
        if feature_name not in feature_names:
            raise ValueError(f"Missing document-type feature: {feature_name}")
        indices.append(feature_names.index(feature_name))

    indicators = scaler.inverse_transform(values)[:, indices]
    if not np.all(np.isclose(indicators, np.rint(indicators), atol=1e-4)):
        raise ValueError("Document-type indicators are not binary after unscaling.")

    active = indicators > 0.5
    if np.any(active.sum(axis=1) != 1):
        raise ValueError("Every row must have exactly one document type.")

    result = np.empty(len(values), dtype=object)
    row_indices, type_indices = np.where(active)
    result[row_indices] = np.asarray(DOCUMENT_TYPES, dtype=object)[type_indices]
    return result


def reconstruction_scores(model, values, device):
    model.eval()
    with torch.no_grad():
        tensor = torch.as_tensor(values, dtype=torch.float32, device=device)
        return ((tensor - model(tensor)) ** 2).mean(dim=1).cpu().numpy()


def calculate_metrics(labels, flags):
    labels = np.asarray(labels, dtype=int)
    flags = np.asarray(flags, dtype=int)
    tp = int(np.sum((labels == 1) & (flags == 1)))
    fp = int(np.sum((labels == 0) & (flags == 1)))
    fn = int(np.sum((labels == 1) & (flags == 0)))
    tn = int(np.sum((labels == 0) & (flags == 0)))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    accuracy = (tp + tn) / len(labels) if len(labels) else 0.0
    return {
        "rows": int(len(labels)),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round(accuracy, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def fit_autoencoder(document_type, X_train, X_validation_clean, params, seed, device):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    model = Autoencoder(
        X_train.shape[1],
        params["hidden"],
        params["bottleneck"],
        params["dropout"],
    ).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE)
    loss_function = nn.MSELoss()
    loader = DataLoader(
        TensorDataset(torch.as_tensor(X_train, dtype=torch.float32)),
        batch_size=BATCH_SIZE,
        shuffle=True,
    )

    best_loss = np.inf
    best_state = None
    wait = 0
    epochs_completed = 0
    for epoch in range(1, params["epochs"] + 1):
        model.train()
        training_loss = 0.0
        for (batch,) in loader:
            batch = batch.to(device)
            optimizer.zero_grad()
            loss = loss_function(model(batch), batch)
            loss.backward()
            optimizer.step()
            training_loss += loss.item() * len(batch)
        training_loss /= len(X_train)

        validation_loss = float(
            reconstruction_scores(model, X_validation_clean, device).mean()
        )
        if validation_loss < best_loss - 1e-6:
            best_loss = validation_loss
            best_state = {
                name: value.detach().cpu().clone()
                for name, value in model.state_dict().items()
            }
            wait = 0
        else:
            wait += 1
        epochs_completed = epoch
        print(
            f"{document_type} Epoch {epoch}/{params['epochs']} "
            f"train_loss={training_loss:.6f} "
            f"validation_loss={validation_loss:.6f}",
            flush=True,
        )
        if wait >= PATIENCE:
            print(
                f"{document_type}: early stopping at "
                f"{epoch}/{params['epochs']} epochs.",
                flush=True,
            )
            break

    if best_state is None:
        raise RuntimeError("Autoencoder training did not produce a checkpoint.")
    model.load_state_dict(best_state)
    return model, best_loss, epochs_completed


def require_files(paths):
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required file not found: {path}")


def main():
    parser = argparse.ArgumentParser(
        description="Train one realistic-data Autoencoder for each document type."
    )
    parser.add_argument("--processed", default="backend/ml/processed_realistic")
    parser.add_argument(
        "--params",
        default="backend/models/realistic_doc_type_autoencoder/best_params.json",
    )
    parser.add_argument(
        "--out", default="backend/models/realistic_doc_type_autoencoder"
    )
    parser.add_argument(
        "--epochs",
        type=int,
        default=None,
        help="Override the tuned epoch limit for all document types.",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.epochs is not None and args.epochs < 1:
        parser.error("--epochs must be greater than zero.")

    processed = Path(args.processed)
    output = Path(args.out)
    params_path = Path(args.params)
    config_path = processed / "preprocess_config.json"
    scaler_path = processed / "scaler.joblib"
    train_path = processed / "X_train.npy"
    validation_path = processed / "X_val.npy"
    validation_raw_path = processed / "val_raw.csv"
    test_path = processed / "X_test.npy"
    test_labels_path = processed / "y_test.npy"
    require_files(
        (
            config_path,
            scaler_path,
            train_path,
            validation_path,
            validation_raw_path,
            test_path,
            test_labels_path,
            params_path,
        )
    )

    with config_path.open(encoding="utf-8") as file:
        preprocess_config = json.load(file)
    with params_path.open(encoding="utf-8") as file:
        tuning_results = json.load(file)
    scaler = joblib.load(scaler_path)
    feature_names = preprocess_config["features"]
    X_train = np.load(train_path)
    X_validation = np.load(validation_path)
    X_test = np.load(test_path)
    y_test = np.load(test_labels_path).astype(int)
    validation_raw = pd.read_csv(validation_raw_path)
    if len(validation_raw) != len(X_validation):
        raise ValueError("val_raw.csv and X_val.npy have different row counts.")
    if len(X_test) != len(y_test):
        raise ValueError("X_test.npy and y_test.npy have different row counts.")
    if not np.isin(y_test, [0, 1]).all():
        raise ValueError("Test labels must contain only 0 or 1.")
    if "doc_type" not in validation_raw or "label" not in validation_raw:
        raise ValueError("val_raw.csv must contain doc_type and label columns.")

    labels = pd.to_numeric(validation_raw["label"], errors="coerce").to_numpy()
    if np.isnan(labels).any() or not np.isin(labels, [0, 1]).all():
        raise ValueError("Validation labels must contain only 0 or 1.")
    labels = labels.astype(int)
    train_types = document_types_from_features(X_train, feature_names, scaler)
    validation_types = document_types_from_features(
        X_validation, feature_names, scaler
    )
    raw_validation_types = (
        validation_raw["doc_type"].astype(str).str.strip().str.lower().to_numpy()
    )
    if not np.array_equal(validation_types, raw_validation_types):
        raise ValueError("Validation document types do not match val_raw.csv.")
    test_types = document_types_from_features(X_test, feature_names, scaler)

    settings_by_type = tuning_results.get("by_document_type", {})
    output.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    test_flags = np.zeros(len(X_test), dtype=int)
    test_metrics_by_type = {}
    for document_type in DOCUMENT_TYPES:
        if document_type not in settings_by_type:
            raise ValueError(f"No tuned settings found for {document_type}.")

        train_mask = train_types == document_type
        type_validation_mask = validation_types == document_type
        validation_mask = type_validation_mask & (labels == 0)
        if not np.any(train_mask):
            raise ValueError(f"No training rows found for {document_type}.")
        if not np.any(validation_mask):
            raise ValueError(f"No clean validation rows found for {document_type}.")

        selected = settings_by_type[document_type]
        params = dict(selected["best_params"])
        if args.epochs is not None:
            params["epochs"] = args.epochs
        model, best_loss, epochs_completed = fit_autoencoder(
            document_type,
            X_train[train_mask],
            X_validation[validation_mask],
            params,
            args.seed,
            device,
        )

        # CHECK: the saved threshold was chosen on the tuner's model. If this retrained model
        # scores validation differently (other seed, epochs or device), the threshold no longer fits.
        type_scores = reconstruction_scores(
            model, X_validation[type_validation_mask], device
        )
        type_labels = labels[type_validation_mask]
        flags = type_scores > float(selected["threshold"])
        fp = int(((type_labels == 0) & flags).sum())
        fn = int(((type_labels == 1) & ~flags).sum())
        expected = selected["validation_metrics"]
        if (fp, fn) != (expected.get("fp"), expected.get("fn")):
            print(
                f"WARNING: {document_type} gives FP={fp}, FN={fn} on validation, "
                f"but tuning reported FP={expected.get('fp')}, FN={expected.get('fn')}. "
                "The saved threshold may not fit this retrained model."
            )

        test_mask = test_types == document_type
        if not np.any(test_mask):
            raise ValueError(f"No test rows found for {document_type}.")
        test_scores = reconstruction_scores(model, X_test[test_mask], device)
        flags = (test_scores > float(selected["threshold"])).astype(int)
        test_flags[test_mask] = flags
        test_metrics_by_type[document_type] = calculate_metrics(
            y_test[test_mask], flags
        )

        model_path = output / f"{document_type}_autoencoder.pt"
        config_output_path = output / f"{document_type}_config.json"
        torch.save(model.cpu().state_dict(), model_path)

        model_config = {
            "document_type": document_type,
            "n_in": int(X_train.shape[1]),
            "hidden": params["hidden"],
            "bottleneck": params["bottleneck"],
            "dropout": params["dropout"],
            "epochs_requested": params["epochs"],
            "epochs_completed": epochs_completed,
            "learning_rate": LEARNING_RATE,
            "batch_size": BATCH_SIZE,
            "best_clean_validation_loss": best_loss,
            "threshold": selected["threshold"],
            "threshold_source": "labeled validation split",
            "validation_metrics": selected["validation_metrics"],
            "train_rows": int(train_mask.sum()),
            "clean_validation_rows": int(validation_mask.sum()),
            "test_data_used_for_training": False,
        }
        config_output_path.write_text(
            json.dumps(model_config, indent=2), encoding="utf-8"
        )
        print(
            f"Trained {document_type}: {int(train_mask.sum())} rows -> {model_path}"
        )

    overall_test_metrics = calculate_metrics(y_test, test_flags)
    report = {
        "test_data_used_for_threshold_selection": False,
        "thresholds": {
            document_type: float(settings_by_type[document_type]["threshold"])
            for document_type in DOCUMENT_TYPES
        },
        "overall_test_metrics": overall_test_metrics,
        "test_metrics_by_document_type": test_metrics_by_type,
    }
    report_path = output / "test_metrics.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("Held-out test metrics:")
    for document_type in DOCUMENT_TYPES:
        result = test_metrics_by_type[document_type]
        print(
            f"{document_type:<20} precision={result['precision']:.3f} "
            f"recall={result['recall']:.3f} F1={result['f1']:.3f} "
            f"accuracy={result['accuracy']:.3f} TP={result['tp']} "
            f"FP={result['fp']} FN={result['fn']} TN={result['tn']}"
        )
    print(
        f"Overall: precision={overall_test_metrics['precision']:.3f} "
        f"recall={overall_test_metrics['recall']:.3f} "
        f"F1={overall_test_metrics['f1']:.3f} "
        f"accuracy={overall_test_metrics['accuracy']:.3f} "
        f"TP={overall_test_metrics['tp']} FP={overall_test_metrics['fp']} "
        f"FN={overall_test_metrics['fn']} TN={overall_test_metrics['tn']}"
    )
    print(f"Saved test metrics to {report_path}")
    print(f"Three Autoencoders saved to {output}")


if __name__ == "__main__":
    main()