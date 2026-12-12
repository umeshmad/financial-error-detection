import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

import features as ft

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="dataset", help="folder that contains ground_truth/")
ap.add_argument("--seed", type=int, default=42)
ap.add_argument("--out", default="backend/ml/processed")
args = ap.parse_args()
data_dir, out = Path(args.data), Path(args.out)
out.mkdir(parents=True, exist_ok=True)
report = {}

# LOAD
gt = data_dir / "ground_truth"


def find(pattern):
    hits = sorted(gt.glob(pattern))
    return hits[0] if hits else None


def load_generator_files():
    meta_path, err_path = find("*metadata*.csv"), find("*errors*.csv")
    print(f"1. reading {meta_path.name}" + (f" and {err_path.name}" if err_path else ""))
    t = pd.read_csv(meta_path)

    t["row_id"] = np.arange(len(t))
    dd = pd.to_datetime(t["document_date"], errors="coerce")
    due = pd.to_datetime(t["due_date"], errors="coerce")
    t["payment_delay_days"] = (due - dd).dt.days                    
    terms = t["payment_terms"].astype(str).str.extract(r"(\d+)")[0].astype(float)
    t["gap_terms"] = t["payment_delay_days"] - terms            
    t["tax"], t["total"] = t["tax_amount"], t["total_amount"]
    t["doc_type"] = t["document_type"]

    # labels: 1 = document has a recorded error, 0 = clean scenario, -1 = corrupted scenario
    scen_bad = t.groupby("scenario_id")["is_corrupted"].transform("any")
    t["label"] = np.where(t["error_types"].notna(), 1, np.where(scen_bad, -1, 0))

    sp = t["split"].astype(str).str.lower().replace({"val": "validation", "valid": "validation", "training": "train"})
    scen_split = sp.groupby(t["scenario_id"]).transform("first")
    has_split = {"train", "test"} <= set(scen_split)
    rng = np.random.default_rng(args.seed)
    if has_split:
        if (sp.groupby(t["scenario_id"]).transform("nunique") > 1).any():
            print("   warning: some scenarios appear in more than one split; the first one is used")
        t["split"] = scen_split
        if "validation" not in set(t["split"]):                   # carve validation
            clean_train = np.array(sorted(set(t.loc[(t["split"] == "train") & (t["label"] == 0), "scenario_id"])))
            rng.shuffle(clean_train)
            t.loc[t["scenario_id"].isin(clean_train[: int(0.15 * len(clean_train))]), "split"] = "validation"
        print("   using the split from the generator:", t.groupby("scenario_id")["split"].first().value_counts().to_dict())
    else:
        clean = np.array(sorted(set(t.loc[~scen_bad, "scenario_id"])))
        rng.shuffle(clean)
        n = len(clean)
        mp = {s: "train" for s in clean[: int(0.70 * n)]}
        mp.update({s: "validation" for s in clean[int(0.70 * n): int(0.85 * n)]})
        mp.update({s: "test" for s in clean[int(0.85 * n):]})
        mp.update({s: "test" for s in set(t.loc[scen_bad, "scenario_id"])})      # corrupted scenarios -> test
        t["split"] = t["scenario_id"].map(mp)
        print("   the files have no split, so one was made by scenario:", pd.Series(mp).value_counts().to_dict())
    return t


if find("*metadata*.csv") is not None:
    tx = load_generator_files()
else:
    transactions_path = gt / "transactions.csv"
    if not transactions_path.exists():
        transactions_path = data_dir / "transactions.csv"
    if not transactions_path.exists():
        raise SystemExit(f"No transactions.csv found in {gt} or {data_dir}.")
    tx = pd.read_csv(transactions_path)
    splits_path = data_dir / "splits.csv"
    if not splits_path.exists():
        splits_path = gt / "splits.csv"
    if "split" not in tx and splits_path.exists():
        tx = tx.merge(pd.read_csv(splits_path), on="scenario_id", how="left")
if "label" in tx:                     
    tx["is_error"] = (tx["label"] == 1).astype(int)
    tx["unclear"] = (tx["label"] == -1)
else:                                 
    errs = pd.read_csv(gt / "errors.csv") if (gt / "errors.csv").exists() else pd.DataFrame(columns=["scenario_id"])
    bad = set(errs["scenario_id"]) if len(errs) else set()
    tx["is_error"] = tx["scenario_id"].isin(bad).astype(int)
    tx["unclear"] = False
if "split" not in tx:
    scenario_not_clean = (tx["is_error"].astype(bool) | tx["unclear"]).groupby(tx["scenario_id"]).transform("any")
    clean_scenarios = np.array(sorted(tx.loc[~scenario_not_clean, "scenario_id"].unique()))
    rng = np.random.default_rng(args.seed)
    rng.shuffle(clean_scenarios)
    n_clean = len(clean_scenarios)
    split_by_scenario = {s: "train" for s in clean_scenarios[: int(0.70 * n_clean)]}
    split_by_scenario.update({
        s: "validation"
        for s in clean_scenarios[int(0.70 * n_clean): int(0.85 * n_clean)]
    })
    split_by_scenario.update({
        s: "test"
        for s in clean_scenarios[int(0.85 * n_clean):]
    })
    bad_scenarios = tx.loc[scenario_not_clean, "scenario_id"].unique()
    split_by_scenario.update({s: "test" for s in bad_scenarios})
    tx["split"] = tx["scenario_id"].map(split_by_scenario)
    print("   no split file found; created scenario-level splits:", pd.Series(split_by_scenario).value_counts().to_dict())
if tx["split"].isna().any():
    raise SystemExit("Some rows have no split.")
print(f"   {len(tx)} documents in {tx['scenario_id'].nunique()} scenarios; "
      f"{int(tx['is_error'].sum())} documents have a recorded error, {int(tx['unclear'].sum())} are unclear (left out of the test metrics)")

# DATA QUALITY CHECK
raw_missing = tx.isna().sum()
raw_missing = raw_missing[raw_missing > 0].to_dict()
report["rows"] = int(len(tx))
report["unclear_rows_left_out"] = int(tx["unclear"].sum())
report["missing_before_cleaning"] = {k: int(v) for k, v in raw_missing.items()}
dup_cols = [c for c in ("scenario_id", "doc_type", "document_number", "document_date", "total") if c in tx]
report["duplicate_rows_kept"] = int(tx.duplicated(subset=dup_cols).sum())
neg = {c: int((pd.to_numeric(tx[c], errors="coerce") < 0).sum())
       for c in ft.AMOUNT_COLS if c in tx and c != "balance"}
report["negative_values"] = {k: v for k, v in neg.items() if v}
used = [c for c in ft.AMOUNT_COLS + ft.OTHER_COLS if c in tx]
report["columns_used"] = used
report["columns_not_found"] = [c for c in ft.AMOUNT_COLS + ft.OTHER_COLS if c not in tx]
print("2. quality check:", json.dumps({k: report[k] for k in
      ("missing_before_cleaning", "duplicate_rows_kept", "negative_values", "columns_not_found")}))

# CLEAN
tx = ft.clean(tx)
print("3. cleaned (text numbers converted, infinities removed, duplicates KEPT because duplicates are errors to detect)")

# FEATURES + ENCODING 
F = ft.make_features(tx)
names = list(F.columns)
if len(names) < 4:
    raise SystemExit(f"Only {len(names)} usable features: {names}. Edit the column lists in features.py.")
print(f"4. built {len(names)} features: {names}")

# SPLIT BY SCENARIO
normal = (tx["is_error"] == 0) & ~tx["unclear"]
tr = (tx["split"] == "train") & normal
va = (tx["split"] == "validation") & normal
te = (tx["split"] == "test") & ~tx["unclear"]      # unclear rows for test metrics
if tr.sum() < 50 or va.sum() < 20:
    raise SystemExit("Too few normal rows. Generate more scenarios or check splits.csv.")
print(f"5. split: train {int(tr.sum())} normal | validation {int(va.sum())} normal | "
      f"test {int(te.sum())} (errors in test: {int(tx.loc[te, 'is_error'].sum())})")

# MISSING VALUES 
medians = F[tr].median().fillna(0.0)
report["missing_features_filled"] = int(F.isna().sum().sum())
F = F.fillna(medians)
print(f"6. filled {report['missing_features_filled']} missing feature values with training medians")

# SCALE
scaler = ft.fit_scaler(F[tr])
X = {k: scaler.transform(F[m]) for k, m in (("train", tr), ("val", va), ("test", te))}
print("7. scaled (mean 0, std 1 on training data)")

# SAVE
for k, arr in X.items():
    np.save(out / f"X_{k}.npy", arr)
np.save(out / "y_test.npy", tx.loc[te, "is_error"].to_numpy())
tx.loc[te, ["scenario_id"]].to_csv(out / "test_ids.csv", index=False)
tx.loc[va].drop(columns=["split", "is_error", "unclear"]).to_csv(out / "val_raw.csv", index=False)   # for the sanity check
joblib.dump(scaler, out / "scaler.joblib")
config = {"features": names, "medians": medians.to_dict(), "scale_floor": ft.SCALE_FLOOR,
          "train_rows": int(tr.sum()), "validation_rows": int(va.sum()), "test_rows": int(te.sum())}
(out / "preprocess_config.json").write_text(json.dumps(config, indent=2))
(out / "preprocess_report.json").write_text(json.dumps(report, indent=2))
print(f"8. saved to {out}: X_train/val/test.npy, y_test.npy, scaler, config and report")