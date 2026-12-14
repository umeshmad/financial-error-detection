import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
from torch import nn


DOCUMENT_TYPES = (
    "sales_invoice",
    "supplier_invoice",
    "payment_receipt",
)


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


def reconstruction_scores(model, values):
    model.eval()
    with torch.no_grad():
        tensor = torch.as_tensor(values, dtype=torch.float32)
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


def allocate_counts(total, weights):
    weights = np.asarray(weights, dtype=float)
    if total <= 0 or weights.sum() <= 0:
        return np.zeros(len(weights), dtype=int)

    exact = total * weights / weights.sum()
    allocation = np.floor(exact).astype(int)
    remainder = total - int(allocation.sum())
    order = np.argsort(-(exact - allocation), kind="stable")
    allocation[order[:remainder]] += 1
    return allocation


def select_or_threshold(scores, labels, lof_flags, target_fn, max_validation_fp):
    thresholds = np.append(
        np.unique(scores), np.nextafter(np.min(scores), -np.inf)
    )
    best = None
    for threshold in thresholds:
        ae_flags = (scores > threshold).astype(int)
        combined_flags = np.logical_or(lof_flags, ae_flags).astype(int)
        combined_metrics = calculate_metrics(labels, combined_flags)
        if combined_metrics["fp"] > max_validation_fp:
            continue

        # FIX: only FN ABOVE the target are penalised. The old abs(fn - target)
        # also punished having FEWER FN than the target and threw recall away.
        objective = (
            max(combined_metrics["fn"] - target_fn, 0),
            combined_metrics["fp"],
            -combined_metrics["f1"],
            float(threshold),
        )
        if best is None or objective < best["objective"]:
            best = {
                "objective": objective,
                "threshold": float(threshold),
                "autoencoder_metrics": calculate_metrics(labels, ae_flags),
                "lof_metrics": calculate_metrics(labels, lof_flags),
                "combined_metrics": combined_metrics,
            }

    if best is None:
        raise ValueError(
            "No Autoencoder threshold kept combined validation FP within its "
            "allocated limit. Check LOF validation false positives or increase "
            "--max-validation-fp."
        )
    return best


def require_files(paths):
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required file not found: {path}")


def load_autoencoder(model_path, config_path):
    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)
    model = Autoencoder(
        config["n_in"],
        config["hidden"],
        config["bottleneck"],
        config["dropout"],
    )
    model.load_state_dict(torch.load(model_path, map_location="cpu"))
    return model


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate per-document-type Autoencoders, LOFs, and their OR "
            "combination on the held-out test split."
        )
    )
    parser.add_argument("--processed", default="backend/ml/processed_realistic")
    parser.add_argument(
        "--autoencoder-models",
        default="backend/models/realistic_doc_type_autoencoder",
    )
    parser.add_argument(
        "--lof-models", default="backend/models/realistic_doc_type_lof_no_bank"
    )
    parser.add_argument("--target-fn", type=int, default=10)
    parser.add_argument("--max-validation-fp", type=int, default=100)
    parser.add_argument("--report", default=None)
    args = parser.parse_args()
    if args.target_fn < 0:
        parser.error("--target-fn must be zero or greater.")
    if args.max_validation_fp < 0:
        parser.error("--max-validation-fp must be zero or greater.")

    processed = Path(args.processed)
    ae_models = Path(args.autoencoder_models)
    lof_models = Path(args.lof_models)
    preprocess_config_path = processed / "preprocess_config.json"
    scaler_path = processed / "scaler.joblib"
    validation_path = processed / "X_val.npy"
    validation_raw_path = processed / "val_raw.csv"
    test_path = processed / "X_test.npy"
    test_labels_path = processed / "y_test.npy"
    tuning_path = ae_models / "best_params.json"
    required = (
        preprocess_config_path,
        scaler_path,
        validation_path,
        validation_raw_path,
        test_path,
        test_labels_path,
        tuning_path,
    )
    for document_type in DOCUMENT_TYPES:
        required += (
            ae_models / f"{document_type}_autoencoder.pt",
            ae_models / f"{document_type}_config.json",
            lof_models / f"{document_type}_lof.joblib",
            lof_models / f"{document_type}_config.json",
        )
    require_files(required)

    with preprocess_config_path.open(encoding="utf-8") as file:
        preprocess_config = json.load(file)
    with tuning_path.open(encoding="utf-8") as file:
        tuning_results = json.load(file)
    scaler = joblib.load(scaler_path)
    feature_names = preprocess_config["features"]
    X_validation = np.load(validation_path)
    X_test = np.load(test_path)
    y_test = np.load(test_labels_path).astype(int)
    validation_raw = pd.read_csv(validation_raw_path)
    if len(validation_raw) != len(X_validation):
        raise ValueError("val_raw.csv and X_val.npy have different row counts.")
    if len(X_test) != len(y_test):
        raise ValueError("X_test.npy and y_test.npy have different row counts.")
    if "doc_type" not in validation_raw or "label" not in validation_raw:
        raise ValueError("val_raw.csv must contain doc_type and label columns.")

    y_validation = pd.to_numeric(
        validation_raw["label"], errors="coerce"
    ).to_numpy()
    if np.isnan(y_validation).any() or not np.isin(y_validation, [0, 1]).all():
        raise ValueError("Validation labels must contain only 0 or 1.")
    y_validation = y_validation.astype(int)
    if not np.isin(y_test, [0, 1]).all():
        raise ValueError("Test labels must contain only 0 or 1.")

    validation_types = document_types_from_features(
        X_validation, feature_names, scaler
    )
    test_types = document_types_from_features(X_test, feature_names, scaler)
    raw_validation_types = (
        validation_raw["doc_type"].astype(str).str.strip().str.lower().to_numpy()
    )
    if not np.array_equal(validation_types, raw_validation_types):
        raise ValueError("Validation document types do not match val_raw.csv.")

    ae_validation_scores = {}
    ae_test_scores = {}
    ae_tuned_thresholds = {}
    lof_thresholds = {}
    lof_validation_flags = {}
    lof_test_flags = {}
    positive_counts = []
    negative_counts = []
    lof_validation_false_positives = []

    for document_type in DOCUMENT_TYPES:
        validation_mask = validation_types == document_type
        test_mask = test_types == document_type
        if not np.any(validation_mask) or not np.any(test_mask):
            raise ValueError(f"Missing validation or test rows for {document_type}.")

        ae_model_path = ae_models / f"{document_type}_autoencoder.pt"
        ae_config_path = ae_models / f"{document_type}_config.json"
        ae_model = load_autoencoder(ae_model_path, ae_config_path)
        ae_validation_scores[document_type] = reconstruction_scores(
            ae_model, X_validation[validation_mask]
        )
        ae_test_scores[document_type] = reconstruction_scores(
            ae_model, X_test[test_mask]
        )

        selected = tuning_results["by_document_type"].get(document_type)
        if selected is None:
            raise ValueError(f"No tuned settings found for {document_type}.")
        ae_tuned_thresholds[document_type] = float(selected["threshold"])

        lof_model_path = lof_models / f"{document_type}_lof.joblib"
        lof_config_path = lof_models / f"{document_type}_config.json"
        with lof_config_path.open(encoding="utf-8") as file:
            lof_config = json.load(file)
        if lof_config.get("threshold") is None:
            raise ValueError(f"No validation threshold saved for LOF {document_type}.")
        lof_threshold = float(lof_config["threshold"])
        lof_thresholds[document_type] = lof_threshold
        lof_model = joblib.load(lof_model_path)
        lof_validation_scores = -lof_model.score_samples(
            X_validation[validation_mask]
        )
        lof_test_scores = -lof_model.score_samples(X_test[test_mask])
        lof_validation_flags[document_type] = (
            lof_validation_scores > lof_threshold
        ).astype(int)
        lof_test_flags[document_type] = (
            lof_test_scores > lof_threshold
        ).astype(int)

        type_labels = y_validation[validation_mask]
        positive_counts.append(int(np.sum(type_labels == 1)))
        negative_counts.append(int(np.sum(type_labels == 0)))
        lof_validation_false_positives.append(
            int(np.sum((type_labels == 0) & (lof_validation_flags[document_type] == 1)))
        )

    target_fn = min(args.target_fn, sum(positive_counts))
    fn_targets = allocate_counts(target_fn, positive_counts)
    base_lof_fp = sum(lof_validation_false_positives)
    if base_lof_fp > args.max_validation_fp:
        raise ValueError(
            f"LOF alone has {base_lof_fp} validation false positives, already above "
            f"the combined limit of {args.max_validation_fp}."
        )
    remaining_fp = args.max_validation_fp - base_lof_fp
    additional_fp_budgets = allocate_counts(remaining_fp, negative_counts)
    fp_budgets = [
        lof_validation_false_positives[index] + int(additional_fp_budgets[index])
        for index in range(len(DOCUMENT_TYPES))
    ]

    thresholds_for_or = {}
    validation_selection = {}
    ae_test_flags = {}
    lof_test_flags_full = np.zeros(len(X_test), dtype=int)
    ae_in_or_test_flags_full = np.zeros(len(X_test), dtype=int)
    combined_test_flags = np.zeros(len(X_test), dtype=int)
    for type_index, document_type in enumerate(DOCUMENT_TYPES):
        validation_mask = validation_types == document_type
        test_mask = test_types == document_type
        selected = select_or_threshold(
            ae_validation_scores[document_type],
            y_validation[validation_mask],
            lof_validation_flags[document_type],
            int(fn_targets[type_index]),
            fp_budgets[type_index],
        )
        thresholds_for_or[document_type] = selected["threshold"]
        validation_selection[document_type] = {
            "target_fn": int(fn_targets[type_index]),
            "max_fp": int(fp_budgets[type_index]),
            "lof_threshold": lof_thresholds[document_type],
            "autoencoder_threshold_for_combined_or": selected["threshold"],
            "autoencoder": selected["autoencoder_metrics"],
            "lof": selected["lof_metrics"],
            "combined_or": selected["combined_metrics"],
        }

        ae_test_flags[document_type] = (
            ae_test_scores[document_type] > selected["threshold"]
        ).astype(int)
        lof_test_flags_full[test_mask] = lof_test_flags[document_type]
        ae_in_or_test_flags_full[test_mask] = ae_test_flags[document_type]
        combined_test_flags[test_mask] = np.logical_or(
            ae_test_flags[document_type], lof_test_flags[document_type]
        ).astype(int)

    tuned_ae_test_flags = np.zeros(len(X_test), dtype=int)
    for document_type in DOCUMENT_TYPES:
        test_mask = test_types == document_type
        tuned_ae_test_flags[test_mask] = (
            ae_test_scores[document_type] > ae_tuned_thresholds[document_type]
        ).astype(int)

    selected_test = np.isin(test_types, DOCUMENT_TYPES)
    by_document_type = {}
    for document_type in DOCUMENT_TYPES:
        mask = test_types == document_type
        by_document_type[document_type] = {
            "autoencoder_tuned_threshold": calculate_metrics(
                y_test[mask], tuned_ae_test_flags[mask]
            ),
            # the Autoencoder part INSIDE the OR uses a different threshold from the standalone
            # Autoencoder, so it is reported here as well (needed for a fair comparison)
            "autoencoder_inside_or": calculate_metrics(
                y_test[mask], ae_in_or_test_flags_full[mask]
            ),
            "separate_lof": calculate_metrics(
                y_test[mask], lof_test_flags_full[mask]
            ),
            "combined_or": calculate_metrics(
                y_test[mask], combined_test_flags[mask]
            ),
        }

    overall = {
        "autoencoder_tuned_threshold": calculate_metrics(
            y_test[selected_test], tuned_ae_test_flags[selected_test]
        ),
        "autoencoder_inside_or": calculate_metrics(
            y_test[selected_test], ae_in_or_test_flags_full[selected_test]
        ),
        "three_separate_lofs": calculate_metrics(
            y_test[selected_test], lof_test_flags_full[selected_test]
        ),
        "combined_or": calculate_metrics(
            y_test[selected_test], combined_test_flags[selected_test]
        ),
    }
    report = {
        "test_data_used_for_threshold_selection": False,
        "lof_thresholds_from_tuning": lof_thresholds,
        "autoencoder_thresholds_from_tuning": ae_tuned_thresholds,
        "autoencoder_thresholds_for_combined_or": thresholds_for_or,
        "combined_or_validation_selection": validation_selection,
        "overall_test_metrics": overall,
        "test_metrics_by_document_type": by_document_type,
    }
    output_path = (
        Path(args.report)
        if args.report
        else ae_models / "or_comparison_report.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Validation-selected thresholds by document type:")
    for document_type in DOCUMENT_TYPES:
        print(
            f"{document_type:<20} LOF={lof_thresholds[document_type]:.8g} "
            f"Autoencoder={ae_tuned_thresholds[document_type]:.8g} "
            f"Autoencoder-for-OR={thresholds_for_or[document_type]:.8g}"
        )
    print("Held-out test metrics:")
    for name, result in overall.items():
        print(
            f"{name:<28} precision={result['precision']:.3f} "
            f"recall={result['recall']:.3f} F1={result['f1']:.3f} "
            f"accuracy={result['accuracy']:.3f} TP={result['tp']} "
            f"FP={result['fp']} FN={result['fn']} TN={result['tn']}"
        )
    print(f"Saved comparison report to {output_path}")


if __name__ == "__main__":
    main()