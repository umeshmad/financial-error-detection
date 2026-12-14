"""
FinSight AI - preprocess for the realistic invoice / receipt data (Autoencoder + LOF, one model per document type).

What changed compared with the old version (everything else is kept the same so the other scripts still load it):
  1. Arithmetic checks as features: total vs subtotal+VAT, total vs sum of lines, line amount vs qty x price.
  2. num_line_items counts only real lines, so an invoice with its lines missing gets 0 (not 1).
  4. Errors are split 50/50 between validation and test, so both have the same error share (clean rows: 70/15/15).
  5. Features for the errors the old features could not see: Sunday dating, receipt dated before its invoice,
     receipt for an unknown invoice, receipt customer different from the invoice customer, supplier bank account
     different from the supplier's usual one, one-off (fake) supplier, repeated amount (duplicate), odd tax ID,
     missing PO, unit price / quantity far from that item's normal level.
  6. Payment status (amount_paid, balance_due) is no longer used for invoices (it only exists after payment).
  7. Missing values are filled with the median of the SAME document type (training rows only).

Leakage rules: the scaler and the medians use clean TRAINING records only. The history features (account mode,
item price median, duplicate counts, supplier invoice counts) never use the label column.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

if __package__:
    from .feature_engineering import SCALE_FLOOR, fit_scaler, make_features
else:
    from feature_engineering import SCALE_FLOOR, fit_scaler, make_features


DOCUMENT_TYPES = (
    "sales_invoice",
    "supplier_invoice",
    "payment_receipt",
)


def document_type_from_source(source_file):
    source_name = Path(str(source_file)).name.strip().lower()
    if "sales_invoice" in source_name:
        return "sales_invoice"
    if "supplier_invoice" in source_name:
        return "supplier_invoice"
    if "payment_receipt" in source_name:
        return "payment_receipt"
    raise ValueError(f"Cannot identify document type from source_file: {source_file}")


def document_type_from_record_type(record_type):
    value = str(record_type).strip().lower()
    if value in ("sales_invoice", "sales_invoice_line"):
        return "sales_invoice"
    if value in ("supplier_invoice", "supplier_invoice_line"):
        return "supplier_invoice"
    if value == "payment_receipt":
        return "payment_receipt"
    raise ValueError(f"Cannot identify document type from record_type: {record_type}")


def required_text_column(data, column, description):
    if column not in data:
        raise ValueError(f"CSV is missing the required {description} column: {column}")
    values = data[column].fillna("").astype(str).str.strip()
    if values.eq("").any():
        raise ValueError(f"Some rows have no {description} in column {column}.")
    return values


def first_number(data, column):
    if column not in data:
        return np.nan
    values = pd.to_numeric(
        data[column].astype(str).str.replace(",", "", regex=False), errors="coerce"
    ).dropna()
    return float(values.iloc[0]) if len(values) else np.nan


def first_text(data, column):
    if column not in data:
        return ""
    values = data[column].dropna().astype(str).str.strip()
    values = values[values != ""]
    return values.iloc[0] if len(values) else ""


def numbers(data, column):
    """Numeric column as a float Series (all NaN if the column does not exist)."""
    if column not in data:
        return pd.Series(np.nan, index=data.index, dtype=float)
    return pd.to_numeric(data[column].astype(str).str.replace(",", "", regex=False), errors="coerce")


def make_group_ids(data):
    group_ids = pd.Series("", index=data.index, dtype=object)
    id_columns = {
        "sales_invoice": ("invoice_number", "sales invoice number"),
        "supplier_invoice": ("supplier_invoice_number", "supplier invoice number"),
        "payment_receipt": ("receipt_number", "receipt number"),
    }
    for document_type in DOCUMENT_TYPES:
        mask = data["doc_type"] == document_type
        rows = data.loc[mask]
        column, description = id_columns[document_type]
        document_id = required_text_column(rows, column, description)
        company_id = required_text_column(rows, "company_id", "company ID")
        group_ids.loc[mask] = document_type + "|" + company_id + "|" + document_id
    if group_ids.eq("").any():
        raise ValueError("Some rows could not be assigned to a document group.")
    return group_ids


# ----------------------------------------------------------------------------------------------
# context built from the whole file WITHOUT labels (what a real system would know from its books)
# ----------------------------------------------------------------------------------------------
def build_context(data):
    ctx = {"sales_invoice": {}, "account_mode": {}, "price_median": {}, "qty_median": {}}

    sales = data[data["doc_type"] == "sales_invoice"]
    if len(sales) and "invoice_number" in sales:
        first = sales.drop_duplicates(["company_id", "invoice_number"])
        names = first["customer_name"] if "customer_name" in first else pd.Series("", index=first.index)
        ctx["sales_invoice"] = {
            (str(c), str(n)): str(name).strip()
            for c, n, name in zip(first["company_id"], first["invoice_number"], names)
        }

    sup = data[data["doc_type"] == "supplier_invoice"]
    if len(sup) and "supplier_account_no" in sup:
        docs = sup.drop_duplicates(["company_id", "supplier_invoice_number"])
        counts = docs.groupby(["company_id", "supplier_id", "supplier_account_no"]).size().reset_index(name="n")
        top = counts.sort_values("n", ascending=False).drop_duplicates(["company_id", "supplier_id"])
        ctx["account_mode"] = {
            (str(c), str(s)): str(a)
            for c, s, a in zip(top["company_id"], top["supplier_id"], top["supplier_account_no"])
        }

    inv = data[data["doc_type"].isin(("sales_invoice", "supplier_invoice"))].copy()
    ctx["std_vat"] = None
    if len(inv) and "vat_rate" in inv:
        rates = numbers(inv, "vat_rate").dropna().round(4)
        rates = rates[rates > 0]
        ctx["std_vat"] = float(rates.mode().iloc[0]) if len(rates) else None
    if len(inv) and "item_code" in inv:
        inv["_price"], inv["_qty"] = numbers(inv, "unit_price"), numbers(inv, "quantity").abs()
        inv = inv[inv["item_code"].fillna("").astype(str).str.strip() != ""]
        for key, col in (("price_median", "_price"), ("qty_median", "_qty")):
            med = inv.groupby(["doc_type", "company_id", "item_code"])[col].median()
            ctx[key] = med.to_dict()
    return ctx


def aggregate_records(data, ctx):
    records = []
    grouped = data.groupby(["doc_type", "record_id"], sort=False)

    for (document_type, _), rows in grouped:
        company = str(rows["company_id"].iloc[0])
        record = {
            "doc_type": document_type,
            "scenario_id": rows["group_id"].iloc[0],
            "group_id": rows["group_id"].iloc[0],
            "company_id": company,
            "label": int(rows["label"].max()),
            # defaults, overwritten below where they apply
            "total_gap": 0.0, "line_sum_gap": 0.0, "line_calc_gap": 0.0, "is_sunday": 0.0,
            "days_after_invoice": np.nan, "po_missing": 0.0, "tax_id_invalid": 0.0,
            "account_changed": 0.0, "invoice_found": 1.0, "customer_mismatch": 0.0,
            "is_cash": 0.0, "bad_vat_rate": 0.0, "has_negative": 0.0, "price_ratio": 0.0, "qty_ratio": 0.0, "party_key": "", "amount_key": np.nan,
        }

        if document_type in ("sales_invoice", "supplier_invoice"):
            invoice_date = pd.to_datetime(first_text(rows, "invoice_date"), errors="coerce")
            due_date = pd.to_datetime(first_text(rows, "due_date"), errors="coerce")
            payment_delay = (
                (due_date - invoice_date).days
                if pd.notna(invoice_date) and pd.notna(due_date)
                else np.nan
            )
            quantities = numbers(rows, "quantity")
            unit_prices = numbers(rows, "unit_price")
            line_numbers = numbers(rows, "line_no")
            has_lines = line_numbers.notna()                  # a row with no line_no is an empty placeholder
            subtotal = first_number(rows, "invoice_subtotal")
            tax = first_number(rows, "invoice_vat_total")
            total = first_number(rows, "invoice_total")

            # 1) arithmetic checks (0 when everything adds up)
            line_net = numbers(rows, "line_net_amount")
            discount = numbers(rows, "discount_pct").fillna(0)
            line_calc = (line_net - quantities * unit_prices * (1 - discount / 100)).abs().max()
            line_sum = numbers(rows, "line_total").sum()
            record["total_gap"] = total - (subtotal + tax) if np.isfinite(total + subtotal + tax) else 0.0
            record["line_sum_gap"] = total - line_sum if np.isfinite(total) else 0.0
            record["line_calc_gap"] = float(line_calc) if pd.notna(line_calc) else 0.0
            record["is_sunday"] = float(invoice_date.weekday() == 6) if pd.notna(invoice_date) else 0.0
            record["po_missing"] = float(first_text(rows, "po_number") == "")
            record["has_negative"] = float(
                bool((quantities < 0).any() or (numbers(rows, "line_total") < 0).any() or total < 0)
            )
            # any line whose VAT rate is neither 0 nor the usual rate (a printed 8 % or 28 % rate, for example)
            line_rates = numbers(rows, "vat_rate").dropna().round(4)
            if ctx["std_vat"] is not None and len(line_rates):
                record["bad_vat_rate"] = float(((line_rates != 0) & (line_rates != ctx["std_vat"])).any())

            # tax id: 9 digits and a VAT number present
            prefix = "customer" if document_type == "sales_invoice" else "supplier"
            tin = "".join(ch for ch in first_text(rows, f"{prefix}_tin") if ch.isdigit())
            record["tax_id_invalid"] = float(len(tin) != 9 or first_text(rows, f"{prefix}_vat_no") == "")
            record["party_key"] = first_text(rows, f"{prefix}_id")
            record["amount_key"] = round(total, 2) if np.isfinite(total) else np.nan

            if document_type == "supplier_invoice":
                usual = ctx["account_mode"].get((company, record["party_key"]), "")
                account = first_text(rows, "supplier_account_no")
                record["account_changed"] = float(usual != "" and account != usual)

            # unit price / quantity compared with this item's normal level in the same company
            price_ratio, qty_ratio = [0.0], [0.0]
            for code, price, qty in zip(
                rows.get("item_code", pd.Series("", index=rows.index)), unit_prices, quantities.abs()
            ):
                typical_price = ctx["price_median"].get((document_type, rows["company_id"].iloc[0], code))
                typical_qty = ctx["qty_median"].get((document_type, rows["company_id"].iloc[0], code))
                if typical_price and np.isfinite(price) and typical_price > 0:
                    price_ratio.append(abs(np.log(max(abs(price), 1e-6) / typical_price)))
                if typical_qty and np.isfinite(qty) and typical_qty > 0:
                    qty_ratio.append(abs(np.log(max(qty, 1e-6) / typical_qty)))
            record["price_ratio"], record["qty_ratio"] = max(price_ratio), max(qty_ratio)

            record.update(
                {
                    "subtotal": subtotal,
                    "tax": tax,
                    "total": total,
                    "payment": np.nan,       # payment status exists only after payment: not used for invoices
                    "balance": np.nan,
                    "unit_price": float(unit_prices.mean()) if unit_prices.notna().any() else np.nan,
                    "quantity": float(quantities.sum()) if quantities.notna().any() else np.nan,
                    "num_line_items": int(has_lines.sum()),
                    "payment_delay_days": payment_delay,
                }
            )
        elif document_type == "payment_receipt":
            amount_received = first_number(rows, "amount_received")
            invoice_no = first_text(rows, "invoice_number")
            receipt_date = pd.to_datetime(first_text(rows, "receipt_date"), errors="coerce")
            invoice_date = pd.to_datetime(first_text(rows, "invoice_date"), errors="coerce")
            sold_to = ctx["sales_invoice"].get((company, invoice_no))
            record["invoice_found"] = float(sold_to is not None)
            record["customer_mismatch"] = float(
                sold_to is not None and sold_to != first_text(rows, "customer_name")
            )
            record["is_sunday"] = float(receipt_date.weekday() == 6) if pd.notna(receipt_date) else 0.0
            if pd.notna(receipt_date) and pd.notna(invoice_date):
                record["days_after_invoice"] = float((receipt_date - invoice_date).days)
            record["is_cash"] = float(first_text(rows, "payment_method") == "cash")
            record["has_negative"] = float(amount_received < 0 or first_number(rows, "balance_before") < 0)
            record["party_key"] = invoice_no
            record["amount_key"] = round(amount_received, 2) if np.isfinite(amount_received) else np.nan
            record.update(
                {
                    "subtotal": first_number(rows, "balance_before"),
                    "tax": np.nan,
                    "total": first_number(rows, "balance_before"),
                    "payment": amount_received,
                    "balance": first_number(rows, "balance_after"),
                    "unit_price": amount_received,
                    "quantity": 1.0,
                    "num_line_items": int(len(rows)),
                    "payment_delay_days": np.nan,
                }
            )
        else:
            raise ValueError(f"Unsupported LOF document type: {document_type}")
        records.append(record)

    return pd.DataFrame(records)


def add_history_features(records):
    """Counts that need other documents (labels are never used)."""
    key = ["doc_type", "company_id", "party_key", "amount_key"]
    same = records.groupby(key, dropna=True)["group_id"].transform("size") - 1
    records["same_amount_count"] = same.reindex(records.index).fillna(0).clip(lower=0).astype(float)
    supplier = records["doc_type"] == "supplier_invoice"
    count = records.loc[supplier].groupby(["company_id", "party_key"])["group_id"].transform("size")
    records["supplier_invoice_count"] = 0.0
    records.loc[supplier, "supplier_invoice_count"] = count.astype(float)
    return records


def split_groups(records, seed):
    """Clean records: 70 % train / 15 % validation / 15 % test.
    Error records: 50 % validation / 50 % test (errors are never used for training), so both splits
    have the same error share and test precision is comparable with what was tuned on validation."""
    group_info = records.groupby("group_id", sort=False).agg(
        doc_type=("doc_type", "first"),
        label=("label", "max"),
    )
    group_to_split = {}
    rng = np.random.default_rng(seed)

    for document_type in DOCUMENT_TYPES:
        type_groups = group_info[group_info["doc_type"] == document_type]
        error_groups = type_groups.index[type_groups["label"] == 1].to_numpy().copy()
        clean_groups = type_groups.index[type_groups["label"] == 0].to_numpy().copy()
        if len(clean_groups) < 3:
            raise ValueError(f"At least three clean groups are needed for {document_type}.")
        if len(error_groups) < 2:
            raise ValueError(
                f"At least two error groups are needed for {document_type} "
                "to create labeled validation and test records."
            )

        rng.shuffle(clean_groups)
        rng.shuffle(error_groups)
        train_count = max(1, int(0.70 * len(clean_groups)))
        validation_count = max(1, int(0.15 * len(clean_groups)))
        if train_count + validation_count >= len(clean_groups):
            train_count = len(clean_groups) - 2
            validation_count = 1

        validation_error_count = min(max(1, len(error_groups) // 2), len(error_groups) - 1)
        for group_id in error_groups[:validation_error_count]:
            group_to_split[group_id] = "validation"
        for group_id in error_groups[validation_error_count:]:
            group_to_split[group_id] = "test"
        for group_id in clean_groups[:train_count]:
            group_to_split[group_id] = "train"
        for group_id in clean_groups[train_count: train_count + validation_count]:
            group_to_split[group_id] = "validation"
        for group_id in clean_groups[train_count + validation_count:]:
            group_to_split[group_id] = "test"

    records["split"] = records["group_id"].map(group_to_split)
    if records["split"].isna().any():
        raise ValueError("Some document groups were not assigned to a split.")
    return records


def main():
    parser = argparse.ArgumentParser(
        description="Preprocess realistic invoice and receipt data for Autoencoder / LOF."
    )
    parser.add_argument(
        "--input",
        default=r"C:\HND AI\Final Project\dataset_output\combined_all_data.csv",
        help="Combined source CSV file.",
    )
    parser.add_argument("--out", default="backend/ml/processed_realistic")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--drop-error-types",
        default="none",
        help="Comma-separated error types whose documents are left out (default: none).",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output = Path(args.out)
    if not input_path.is_file():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    data = pd.read_csv(input_path, dtype=str, keep_default_na=False)
    source_rows = len(data)
    if "label" not in data:
        raise ValueError("CSV is missing required columns: ['label']")

    if "source_file" in data:
        data["doc_type"] = data["source_file"].map(document_type_from_source)
    elif "record_type" in data:
        data["doc_type"] = data["record_type"].map(document_type_from_record_type)
    else:
        raise ValueError("CSV must contain either a source_file or record_type column.")
    data = data.loc[data["doc_type"].isin(DOCUMENT_TYPES)].copy()
    if data.empty:
        raise ValueError("No sales invoices, supplier invoices, or receipts were found.")

    dropped_error_rows = 0
    drop_types = {t.strip() for t in args.drop_error_types.split(",") if t.strip() and t.strip().lower() != "none"}
    if drop_types and "error_type" in data:
        drop_mask = data["error_type"].fillna("").astype(str).str.strip().isin(drop_types)
        dropped_error_rows = int(drop_mask.sum())
        data = data.loc[~drop_mask].copy()
        print(f"Left out {dropped_error_rows} rows with error type {sorted(drop_types)}")

    labels = pd.to_numeric(data["label"], errors="coerce")
    if "error_type" in data:
        has_error_type = data["error_type"].fillna("").astype(str).str.strip().ne("")
        labels = labels.fillna(has_error_type.astype(int))
    if labels.isna().any() or not labels.isin([0, 1]).all():
        raise ValueError("The label column must contain only 0 (normal) or 1 (error).")
    data["label"] = labels.astype(int)
    data["company_id"] = data["company_id"].astype(str).str.strip()

    data["group_id"] = make_group_ids(data)
    data["record_id"] = data["group_id"]
    context = build_context(data)
    records = aggregate_records(data, context)
    records = add_history_features(records)
    records = split_groups(records, args.seed)

    train_mask = (records["split"] == "train") & (records["label"] == 0)
    validation_mask = records["split"] == "validation"
    test_mask = records["split"] == "test"
    for document_type in DOCUMENT_TYPES:
        is_type = records["doc_type"] == document_type
        if not np.any(train_mask & is_type):
            raise ValueError(f"No clean training records for {document_type}.")
        if not np.any(validation_mask & is_type):
            raise ValueError(f"No clean validation records for {document_type}.")
        validation_labels = records.loc[validation_mask & is_type, "label"]
        if not validation_labels.eq(0).any() or not validation_labels.eq(1).any():
            raise ValueError(f"Validation needs both clean and error records for {document_type}.")
        if not np.any(test_mask & is_type):
            raise ValueError(f"No test records for {document_type}.")

    feature_frame = make_features(records)
    feature_names = list(feature_frame.columns)
    medians = feature_frame.loc[train_mask].median().fillna(0.0)          # global (kept for other scripts)
    medians_by_type = {}
    for document_type in DOCUMENT_TYPES:                                  # fill with the same type's training median
        is_type = records["doc_type"] == document_type
        type_median = feature_frame.loc[train_mask & is_type].median().fillna(0.0)
        medians_by_type[document_type] = type_median.to_dict()
        feature_frame.loc[is_type] = feature_frame.loc[is_type].fillna(type_median)
    feature_frame = feature_frame.fillna(medians).fillna(0.0)
    scaler = fit_scaler(feature_frame.loc[train_mask])
    # Use the training-data standard deviation so the scale floor also applies to constant features.
    train_std = feature_frame.loc[train_mask].to_numpy(dtype=float).std(axis=0)
    scaler.scale_ = np.maximum(train_std, SCALE_FLOOR)

    X_train = scaler.transform(feature_frame.loc[train_mask])
    X_validation = scaler.transform(feature_frame.loc[validation_mask])
    X_test = scaler.transform(feature_frame.loc[test_mask])
    test_records = records.loc[test_mask]
    validation_records = records.loc[validation_mask]

    output.mkdir(parents=True, exist_ok=True)
    np.save(output / "X_train.npy", X_train)
    np.save(output / "X_val.npy", X_validation)
    np.save(output / "X_test.npy", X_test)
    np.save(output / "y_test.npy", test_records["label"].to_numpy(dtype=int))
    pd.DataFrame({"scenario_id": test_records["group_id"].to_numpy(),
                  "doc_type": test_records["doc_type"].to_numpy()}).to_csv(output / "test_ids.csv", index=False)
    validation_records[["scenario_id", "doc_type", "label"]].to_csv(output / "val_raw.csv", index=False)
    joblib.dump(scaler, output / "scaler.joblib")

    config = {
        "features": feature_names,
        "medians": medians.to_dict(),
        "medians_by_doc_type": medians_by_type,
        "scale_floor": SCALE_FLOOR,
        "input_file": str(input_path),
        "record_granularity": {
            "sales_invoice": "one row per invoice, aggregating line items",
            "supplier_invoice": "one row per supplier invoice, aggregating line items",
            "payment_receipt": "one row per receipt",
        },
        "train_rows": int(train_mask.sum()),
        "validation_rows": int(validation_mask.sum()),
        "test_rows": int(test_mask.sum()),
    }
    (output / "preprocess_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    report = {
        "source_rows": source_rows,
        "source_rows_used": int(len(data)),
        "rows_left_out_by_error_type": dropped_error_rows,
        "records_after_aggregation": int(len(records)),
        "records_by_document_type": {n: int((records["doc_type"] == n).sum()) for n in DOCUMENT_TYPES},
        "rows_by_split": {n: int((records["split"] == n).sum()) for n in ("train", "validation", "test")},
        "errors_by_split": {
            n: int(((records["split"] == n) & (records["label"] == 1)).sum())
            for n in ("train", "validation", "test")
        },
        "groups_by_split": {
            n: int(records.loc[records["split"] == n, "group_id"].nunique())
            for n in ("train", "validation", "test")
        },
        "n_features": len(feature_names),
    }
    (output / "preprocess_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Saved processed data to {output}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()