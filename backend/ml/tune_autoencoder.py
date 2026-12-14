import argparse
import itertools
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
PARAMETER_GRID = {
    "hidden": (8, 16, 32, 64),
    "bottleneck": (2, 4, 6, 8),
    "dropout": (0.0, 0.1, 0.2, 0.3),
    "epochs": (50, 100, 200, 300, 400),
}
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


def reconstruction_scores(model, values, device):
    model.eval()
    with torch.no_grad():
        tensor = torch.as_tensor(values, dtype=torch.float32, device=device)
        return ((tensor - model(tensor)) ** 2).mean(dim=1).cpu().numpy()


def calculate_metrics(labels, flags):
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


def select_threshold(scores, labels, target_fn, max_validation_fp):
    thresholds = np.append(
        np.unique(scores), np.nextafter(np.min(scores), -np.inf)
    )
    best = None
    for threshold in thresholds:
        flags = (scores > threshold).astype(int)
        result = calculate_metrics(labels, flags)
        if result["fp"] > max_validation_fp:
            continue
        # FIX: only FN ABOVE the target are penalised. The old abs(fn - target)
        # also punished having FEWER FN than the target and threw recall away.
        objective = (
            max(result["fn"] - target_fn, 0),
            result["fp"],
            -result["f1"],
            float(threshold),
        )
        if best is None or objective < best["objective"]:
            best = {
                "objective": objective,
                "threshold": float(threshold),
                "metrics": result,
            }

    if best is None:
        raise ValueError("No validation threshold satisfies the false-positive limit.")
    return best


def make_parameter_sets(trials):
    all_parameters = [
        {
            "hidden": hidden,
            "bottleneck": bottleneck,
            "dropout": dropout,
            "epochs": epochs,
        }
        for hidden, bottleneck, dropout, epochs in itertools.product(
            PARAMETER_GRID["hidden"],
            PARAMETER_GRID["bottleneck"],
            PARAMETER_GRID["dropout"],
            PARAMETER_GRID["epochs"],
        )
    ]
    if trials > len(all_parameters):
        raise ValueError(
            f"Requested {trials} trials, but the grid has only "
            f"{len(all_parameters)} configurations."
        )
    if trials == len(all_parameters):
        return all_parameters, len(all_parameters)

    indices = np.linspace(0, len(all_parameters) - 1, num=trials, dtype=int)
    return [all_parameters[index] for index in indices], len(all_parameters)


def fit_autoencoder(X_train, X_validation_clean, params, seed, device):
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
    for _ in range(params["epochs"]):
        model.train()
        for (batch,) in loader:
            batch = batch.to(device)
            optimizer.zero_grad()
            loss_function(model(batch), batch).backward()
            optimizer.step()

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
        if wait >= PATIENCE:
            break

    if best_state is None:
        raise RuntimeError("Autoencoder training did not produce a checkpoint.")
    model.load_state_dict(best_state)
    return model, best_loss


def require_files(paths):
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required file not found: {path}")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Grid-search separate Autoencoder settings for each document type "
            "using validation data only."
        )
    )
    parser.add_argument("--processed", default="backend/ml/processed_realistic")
    parser.add_argument(
        "--out",
        default="backend/models/realistic_doc_type_autoencoder/best_params.json",
        help="Where to save the selected settings.",
    )
    parser.add_argument("--target-fn", type=int, default=10)
    parser.add_argument("--max-validation-fp", type=int, default=100)
    parser.add_argument(
        "--trials",
        type=int,
        default=30,
        help="Grid configurations to test per document type (maximum 320).",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.target_fn < 0:
        parser.error("--target-fn must be zero or greater.")
    if args.max_validation_fp < 0:
        parser.error("--max-validation-fp must be zero or greater.")
    if args.trials < 1:
        parser.error("--trials must be greater than zero.")

    processed = Path(args.processed)
    config_path = processed / "preprocess_config.json"
    scaler_path = processed / "scaler.joblib"
    train_path = processed / "X_train.npy"
    validation_path = processed / "X_val.npy"
    validation_raw_path = processed / "val_raw.csv"
    require_files(
        (config_path, scaler_path, train_path, validation_path, validation_raw_path)
    )

    with config_path.open(encoding="utf-8") as file:
        preprocess_config = json.load(file)
    scaler = joblib.load(scaler_path)
    feature_names = preprocess_config["features"]
    X_train = np.load(train_path)
    X_validation = np.load(validation_path)
    validation_raw = pd.read_csv(validation_raw_path)
    if len(validation_raw) != len(X_validation):
        raise ValueError("val_raw.csv and X_val.npy have different row counts.")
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

    positive_counts = []
    negative_counts = []
    for document_type in DOCUMENT_TYPES:
        train_mask = train_types == document_type
        validation_mask = validation_types == document_type
        type_labels = labels[validation_mask]
        if not np.any(train_mask):
            raise ValueError(f"No training rows found for {document_type}.")
        if not np.any(type_labels == 0) or not np.any(type_labels == 1):
            raise ValueError(
                f"Validation needs both clean and error rows for {document_type}."
            )
        positive_counts.append(int(np.sum(type_labels == 1)))
        negative_counts.append(int(np.sum(type_labels == 0)))

    target_fn = min(args.target_fn, sum(positive_counts))
    fp_cap = min(args.max_validation_fp, sum(negative_counts))
    fn_targets = allocate_counts(target_fn, positive_counts)
    fp_budgets = allocate_counts(fp_cap, negative_counts)
    try:
        parameter_sets, full_grid_size = make_parameter_sets(args.trials)
    except ValueError as error:
        parser.error(str(error))

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    best_by_type = {}
    for type_index, document_type in enumerate(DOCUMENT_TYPES):
        train_mask = train_types == document_type
        validation_mask = validation_types == document_type
        type_train = X_train[train_mask]
        type_validation = X_validation[validation_mask]
        type_labels = labels[validation_mask]
        clean_validation = type_validation[type_labels == 0]
        best = None

        print(
            f"Tuning {document_type}: {len(parameter_sets)} trials on {device}",
            flush=True,
        )
        for trial_number, params in enumerate(parameter_sets, start=1):
            model, clean_validation_loss = fit_autoencoder(
                type_train, clean_validation, params, args.seed, device
            )
            scores = reconstruction_scores(model, type_validation, device)
            selected = select_threshold(
                scores,
                type_labels,
                int(fn_targets[type_index]),
                int(fp_budgets[type_index]),
            )
            objective = (*selected["objective"][:3], trial_number)
            if best is None or objective < best["objective"]:
                best = {
                    "objective": objective,
                    "params": params,
                    "threshold": selected["threshold"],
                    "metrics": selected["metrics"],
                    "clean_validation_loss": clean_validation_loss,
                }
            current_best = best["metrics"]
            print(
                f"\r{document_type}: {trial_number}/{len(parameter_sets)} "
                f"current best F1={current_best['f1']:.3f} "
                f"FN={current_best['fn']} FP={current_best['fp']}",
                end="",
                flush=True,
            )

        print()
        if best is None:
            raise RuntimeError(f"No setting was selected for {document_type}.")
        best_by_type[document_type] = {
            "best_params": best["params"],
            "threshold": best["threshold"],
            "target_validation_fn": int(fn_targets[type_index]),
            "validation_fp_budget": int(fp_budgets[type_index]),
            "clean_validation_loss": best["clean_validation_loss"],
            "validation_metrics": best["metrics"],
            "trials_completed": len(parameter_sets),
            "full_grid_size": full_grid_size,
        }
        result = best["metrics"]
        print(
            f"Best {document_type}: TP={result['tp']} FP={result['fp']} "
            f"FN={result['fn']} TN={result['tn']} "
            f"params={best['params']}",
            flush=True,
        )

    totals = {
        key: sum(item["validation_metrics"][key] for item in best_by_type.values())
        for key in ("tp", "fp", "fn", "tn")
    }
    report = {
        "selection_source": "labeled validation split only",
        "test_data_used_for_tuning": False,
        "target_validation_fn_total": args.target_fn,
        "max_validation_fp_total": args.max_validation_fp,
        "trials_per_document_type": args.trials,
        "fixed_settings": {
            "learning_rate": LEARNING_RATE,
            "batch_size": BATCH_SIZE,
            "early_stopping_patience": PATIENCE,
        },
        "grid": PARAMETER_GRID,
        "validation_totals": totals,
        "by_document_type": best_by_type,
    }
    output_path = Path(args.out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"Validation totals: TP={totals['tp']} FP={totals['fp']} "
        f"FN={totals['fn']} TN={totals['tn']}"
    )
    print(f"Saved best settings to {output_path}")


if __name__ == "__main__":
    main()