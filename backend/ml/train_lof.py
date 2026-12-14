import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.neighbors import LocalOutlierFactor


DOCUMENT_TYPES = (
    "sales_invoice",
    "supplier_invoice",
    "payment_receipt",
)


def document_types_from_features(values, feature_names, scaler):
    indicator_indices = []
    for document_type in DOCUMENT_TYPES:
        feature_name = f"is_{document_type}"
        if feature_name not in feature_names:
            raise ValueError(f"Missing document-type feature: {feature_name}")
        indicator_indices.append(feature_names.index(feature_name))

    unscaled = scaler.inverse_transform(values)
    indicators = unscaled[:, indicator_indices]
    if not np.all(np.isclose(indicators, np.rint(indicators), atol=1e-4)):
        raise ValueError("Document-type indicators are not binary after unscaling.")

    active = indicators > 0.5
    if np.any(active.sum(axis=1) > 1):
        raise ValueError("A row has more than one selected document type.")

    document_types = np.full(len(values), "", dtype=object)
    row_indices, type_indices = np.where(active)
    document_types[row_indices] = np.asarray(DOCUMENT_TYPES, dtype=object)[type_indices]
    return document_types


def require_files(paths):
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required file not found: {path}")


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


def main():
    parser = argparse.ArgumentParser(
        description="Train each realistic-data LOF using validation-selected settings."
    )
    parser.add_argument("--processed", default="backend/ml/processed_realistic")
    parser.add_argument(
        "--out", default="backend/models/realistic_doc_type_lof_no_bank"
    )
    args = parser.parse_args()

    processed = Path(args.processed)
    output = Path(args.out)
    config_path = processed / "preprocess_config.json"
    best_params_path = processed / "lof_best_params.json"
    scaler_path = processed / "scaler.joblib"
    train_path = processed / "X_train.npy"
    validation_path = processed / "X_val.npy"
    validation_raw_path = processed / "val_raw.csv"
    test_path = processed / "X_test.npy"
    test_labels_path = processed / "y_test.npy"
    require_files(
        (
            config_path,
            best_params_path,
            scaler_path,
            train_path,
            validation_path,
            validation_raw_path,
            test_path,
            test_labels_path,
        )
    )

    with config_path.open(encoding="utf-8") as file:
        preprocess_config = json.load(file)
    with best_params_path.open(encoding="utf-8") as file:
        tuned_settings = json.load(file)
    feature_names = preprocess_config["features"]
    scaler = joblib.load(scaler_path)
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

    train_types = document_types_from_features(X_train, feature_names, scaler)
    validation_types = (
        validation_raw["doc_type"].astype(str).str.strip().str.lower().to_numpy()
    )
    recovered_validation_types = document_types_from_features(
        X_validation, feature_names, scaler
    )
    for document_type in DOCUMENT_TYPES:
        if not np.array_equal(
            recovered_validation_types == document_type,
            validation_types == document_type,
        ):
            raise ValueError(
                f"Validation type indicators do not match val_raw.csv for {document_type}."
            )

    test_types = document_types_from_features(X_test, feature_names, scaler)
    test_flags = np.zeros(len(X_test), dtype=int)
    test_metrics_by_type = {}
    thresholds = {}
    output.mkdir(parents=True, exist_ok=True)
    for document_type in DOCUMENT_TYPES:
        if document_type not in tuned_settings.get("by_document_type", {}):
            raise ValueError(
                f"No tuned LOF settings found for {document_type} in "
                f"{best_params_path}."
            )
        selected = tuned_settings["by_document_type"][document_type]
        lof_params = selected["best_params"]
        threshold = float(selected["threshold"])
        train_mask = train_types == document_type
        if not np.any(train_mask):
            raise ValueError(f"No training rows found for {document_type}.")
        if int(train_mask.sum()) <= int(lof_params["n_neighbors"]):
            raise ValueError(
                f"{document_type} has {int(train_mask.sum())} training rows, "
                f"but LOF needs more than {lof_params['n_neighbors']}."
            )

        model = LocalOutlierFactor(novelty=True, **lof_params)
        model.fit(X_train[train_mask])
        test_mask = test_types == document_type
        if not np.any(test_mask):
            raise ValueError(f"No test rows found for {document_type}.")
        test_scores = -model.score_samples(X_test[test_mask])
        flags = (test_scores > threshold).astype(int)
        test_flags[test_mask] = flags
        test_metrics_by_type[document_type] = calculate_metrics(
            y_test[test_mask], flags
        )
        thresholds[document_type] = threshold

        model_path = output / f"{document_type}_lof.joblib"
        config_output_path = output / f"{document_type}_config.json"
        joblib.dump(model, model_path)

        config = {
            "document_type": document_type,
            "lof_params": lof_params,
            "threshold": threshold,
            "threshold_source": "labeled validation split",
            "validation_metrics": selected["validation_metrics"],
            "target_validation_fn": selected["target_validation_fn"],
            "validation_fp_budget": selected["validation_fp_budget"],
            "train_rows": int(train_mask.sum()),
            "parameters_are_tuned": True,
        }
        config_output_path.write_text(
            json.dumps(config, indent=2), encoding="utf-8"
        )
        print(f"Trained {document_type}: {int(train_mask.sum())} rows -> {model_path}")

    overall_test_metrics = calculate_metrics(y_test, test_flags)
    report = {
        "test_data_used_for_threshold_selection": False,
        "thresholds": thresholds,
        "overall_test_metrics": overall_test_metrics,
        "test_metrics_by_document_type": test_metrics_by_type,
    }
    report_path = output / "test_metrics.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Three LOF models saved to {output}")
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


if __name__ == "__main__":
    main()
