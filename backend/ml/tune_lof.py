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
    indices = []
    for document_type in DOCUMENT_TYPES:
        feature_name = f"is_{document_type}"
        if feature_name not in feature_names:
            raise ValueError(f"Missing document-type feature: {feature_name}")
        indices.append(feature_names.index(feature_name))

    unscaled = scaler.inverse_transform(values)
    indicators = unscaled[:, indices]
    if not np.all(np.isclose(indicators, np.rint(indicators), atol=1e-4)):
        raise ValueError("Document-type indicators are not binary after unscaling.")

    active = indicators > 0.5
    if np.any(active.sum(axis=1) > 1):
        raise ValueError("A row has more than one selected document type.")

    result = np.full(len(values), "", dtype=object)
    row_indices, type_indices = np.where(active)
    result[row_indices] = np.asarray(DOCUMENT_TYPES, dtype=object)[type_indices]
    return result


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


def parse_int_values(value, argument_name):
    try:
        values = [int(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as error:
        raise ValueError(f"{argument_name} must be a comma-separated integer list.") from error
    values = list(dict.fromkeys(values))
    if not values or any(item < 1 for item in values):
        raise ValueError(f"{argument_name} must contain positive integers.")
    return values


def parse_text_values(value, argument_name):
    values = [item.strip().lower() for item in value.split(",") if item.strip()]
    values = list(dict.fromkeys(values))
    if not values:
        raise ValueError(f"{argument_name} must contain at least one value.")
    return values


def parameter_grid(
    training_rows, neighbors, leaf_sizes, metrics, p_values, trial_limit
):
    neighbor_counts = [count for count in neighbors if count < training_rows]
    if not neighbor_counts:
        raise ValueError(
            "No requested n_neighbors value is smaller than the training set."
        )

    grid = []
    for neighbor_count in neighbor_counts:
        for leaf_size in leaf_sizes:
            for metric in metrics:
                metric_p_values = p_values if metric == "minkowski" else [2]
                for p in metric_p_values:
                    grid.append(
                        {
                            "n_neighbors": neighbor_count,
                            "leaf_size": leaf_size,
                            "metric": metric,
                            "p": p,
                        }
                    )
    # trials = 0 means "use the whole grid" (so the default always matches the grid size)
    if trial_limit == 0:
        return grid, len(grid)
    if trial_limit > len(grid):
        raise ValueError(
            f"Requested {trial_limit} trials, but this grid has only {len(grid)} "
            "combinations. Add parameter values or lower --trials."
        )
    if trial_limit == len(grid):
        return grid, len(grid)

    grid_size = len(grid)
    selected_indices = np.linspace(0, grid_size - 1, num=trial_limit, dtype=int)
    selected = [grid[index] for index in selected_indices]
    return selected, grid_size


def validation_thresholds(scores, labels, max_false_positives):
    unique_scores = np.unique(scores)
    normal_scores = np.sort(scores[np.asarray(labels) == 0])
    false_positives = len(normal_scores) - np.searchsorted(
        normal_scores, unique_scores, side="right"
    )
    return unique_scores[false_positives <= max_false_positives]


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
    return {
        "rows": int(len(labels)),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def require_files(paths):
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required file not found: {path}")


def main():
    parser = argparse.ArgumentParser(
        description="Tune one LOF configuration per document type using validation data."
    )
    parser.add_argument("--processed", default="backend/ml/processed_realistic")
    parser.add_argument("--target-fn", type=int, default=25)
    parser.add_argument(
        "--trials",
        type=int,
        default=600,
        help="Number of grid combinations to evaluate per document type.",
    )
    parser.add_argument(
        "--max-validation-fp",
        type=int,
        default=200,
        help="Maximum total false positives across the three validation subsets.",
    )
    parser.add_argument(
        "--n-neighbors",
        default=",".join(str(value) for value in range(2, 302, 2)),
        help="Comma-separated LOF neighbor counts to try.",
    )
    # leaf_size only changes speed (not scores), and minkowski p=1 / p=2 duplicate
    # manhattan / euclidean, so the default grid keeps only settings that really differ.
    parser.add_argument(
        "--leaf-sizes",
        default="30",
        help="Comma-separated tree leaf sizes to try (does not change the scores).",
    )
    parser.add_argument(
        "--metrics",
        default="minkowski,chebyshev",
        help="Comma-separated distance metrics to try.",
    )
    parser.add_argument(
        "--p-values",
        default="1,2,3",
        help="Comma-separated Minkowski p values to try (1 = manhattan, 2 = euclidean).",
    )
    args = parser.parse_args()
    if args.target_fn < 0:
        parser.error("--target-fn must be zero or greater.")
    if args.trials < 0:
        parser.error("--trials must be zero or greater.")
    if args.max_validation_fp < 0:
        parser.error("--max-validation-fp must be zero or greater.")
    try:
        neighbor_values = parse_int_values(args.n_neighbors, "--n-neighbors")
        leaf_size_values = parse_int_values(args.leaf_sizes, "--leaf-sizes")
        metric_values = parse_text_values(args.metrics, "--metrics")
        p_values = parse_int_values(args.p_values, "--p-values")
    except ValueError as error:
        parser.error(str(error))

    processed = Path(args.processed)
    config_path = processed / "preprocess_config.json"
    scaler_path = processed / "scaler.joblib"
    train_path = processed / "X_train.npy"
    validation_path = processed / "X_val.npy"
    validation_raw_path = processed / "val_raw.csv"
    require_files(
        (
            config_path,
            scaler_path,
            train_path,
            validation_path,
            validation_raw_path,
        )
    )

    with config_path.open(encoding="utf-8") as file:
        preprocess_config = json.load(file)
    feature_names = preprocess_config["features"]
    scaler = joblib.load(scaler_path)
    X_train = np.load(train_path)
    X_validation = np.load(validation_path)
    validation_raw = pd.read_csv(validation_raw_path)
    if len(validation_raw) != len(X_validation):
        raise ValueError("val_raw.csv and X_val.npy have different row counts.")
    if "doc_type" not in validation_raw or "label" not in validation_raw:
        raise ValueError("val_raw.csv must contain doc_type and label columns.")

    y_validation = pd.to_numeric(
        validation_raw["label"], errors="coerce"
    ).to_numpy()
    if np.isnan(y_validation).any() or not np.isin(y_validation, [0, 1]).all():
        raise ValueError("Validation labels must contain only 0 (normal) or 1 (error).")
    y_validation = y_validation.astype(int)
    train_types = document_types_from_features(X_train, feature_names, scaler)
    validation_types = document_types_from_features(
        X_validation, feature_names, scaler
    )
    raw_validation_types = (
        validation_raw["doc_type"].astype(str).str.strip().str.lower().to_numpy()
    )
    if not np.array_equal(validation_types, raw_validation_types):
        raise ValueError("Validation document types do not match val_raw.csv.")

    positive_counts = []
    negative_counts = []
    validation_masks = {}
    training_masks = {}
    for document_type in DOCUMENT_TYPES:
        training_masks[document_type] = train_types == document_type
        validation_masks[document_type] = validation_types == document_type
        mask = validation_masks[document_type]
        labels = y_validation[mask]
        if not np.any(training_masks[document_type]):
            raise ValueError(f"No training rows found for {document_type}.")
        if not np.any(labels == 1) or not np.any(labels == 0):
            raise ValueError(
                f"Validation needs both clean and error rows for {document_type}. "
                "Rerun preprocess_realistic.py to create the labeled validation split."
            )
        positive_counts.append(int(np.sum(labels == 1)))
        negative_counts.append(int(np.sum(labels == 0)))

    target_fn = min(args.target_fn, sum(positive_counts))
    fp_cap = min(args.max_validation_fp, sum(negative_counts))
    fn_targets = allocate_counts(target_fn, positive_counts)
    fp_budgets = allocate_counts(fp_cap, negative_counts)

    best_by_type = {}
    for index, document_type in enumerate(DOCUMENT_TYPES):
        train_mask = training_masks[document_type]
        validation_mask = validation_masks[document_type]
        labels = y_validation[validation_mask]
        type_train = X_train[train_mask]
        type_validation = X_validation[validation_mask]
        try:
            candidates, full_grid_size = parameter_grid(
                len(type_train),
                neighbor_values,
                leaf_size_values,
                metric_values,
                p_values,
                args.trials,
            )
        except ValueError as error:
            parser.error(str(error))
        best = None

        print(
            f"Tuning {document_type}: {len(candidates)} grid trials",
            flush=True,
        )
        for trial_number, params in enumerate(candidates, start=1):
            print(
                f"\r{document_type}: {trial_number}/{len(candidates)} "
                f"{params}",
                end="",
                flush=True,
            )
            model = LocalOutlierFactor(novelty=True, **params)
            model.fit(type_train)
            scores = -model.score_samples(type_validation)
            thresholds = validation_thresholds(
                scores, labels, int(fp_budgets[index])
            )
            for threshold in thresholds:
                flags = (scores > threshold).astype(int)
                result = calculate_metrics(labels, flags)
                # FIX: only FN ABOVE the target are penalised. The old abs(fn - target)
                # also punished having FEWER FN than the target and threw recall away.
                objective = (
                    max(result["fn"] - int(fn_targets[index]), 0),
                    result["fp"],
                    -result["f1"],
                    params["n_neighbors"],
                    params["p"],
                    float(threshold),
                )
                if best is None or objective < best["objective"]:
                    best = {
                        "objective": objective,
                        "params": params,
                        "threshold": float(threshold),
                        "metrics": result,
                    }

        print()
        if best is None:
            raise ValueError(f"No LOF candidate was found for {document_type}.")
        best_by_type[document_type] = {
            "best_params": best["params"],
            "threshold": best["threshold"],
            "target_validation_fn": int(fn_targets[index]),
            "validation_fp_budget": int(fp_budgets[index]),
            "validation_metrics": best["metrics"],
            "tried_parameter_sets": len(candidates),
            "full_grid_size": full_grid_size,
        }
        validation_result = best["metrics"]
        print(
            f"Best {document_type}: validation FP={validation_result['fp']} "
            f"FN={validation_result['fn']} params={best['params']}",
            flush=True,
        )

    total_validation_result = {
        "tp": sum(item["validation_metrics"]["tp"] for item in best_by_type.values()),
        "fp": sum(item["validation_metrics"]["fp"] for item in best_by_type.values()),
        "fn": sum(item["validation_metrics"]["fn"] for item in best_by_type.values()),
        "tn": sum(item["validation_metrics"]["tn"] for item in best_by_type.values()),
    }
    summary = {
        "selection_source": "labeled validation split only",
        "test_data_used_for_tuning": False,
        "target_validation_fn_total": args.target_fn,
        "validation_fp_cap_total": args.max_validation_fp,
        "trials_per_document_type": args.trials,
        "grid": {
            "n_neighbors": neighbor_values,
            "leaf_sizes": leaf_size_values,
            "metrics": metric_values,
            "minkowski_p_values": p_values,
        },
        "validation_result_total": total_validation_result,
        "by_document_type": best_by_type,
    }
    output_path = processed / "lof_best_params.json"
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("Selected LOF settings using validation data:")
    for document_type in DOCUMENT_TYPES:
        result = best_by_type[document_type]["validation_metrics"]
        params = best_by_type[document_type]["best_params"]
        print(
            f"{document_type:<20} params={params} "
            f"TP={result['tp']} FP={result['fp']} "
            f"FN={result['fn']} TN={result['tn']}"
        )
    print(
        f"Validation totals: TP={total_validation_result['tp']} "
        f"FP={total_validation_result['fp']} "
        f"FN={total_validation_result['fn']} "
        f"TN={total_validation_result['tn']}"
    )
    print(f"Saved selected settings to {output_path}")


if __name__ == "__main__":
    main()