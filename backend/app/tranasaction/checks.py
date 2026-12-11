from datetime import date
from decimal import Decimal
from ..upload.extractor import check_bank_statement,check_invoice,check_register
INVOICE_TYPES = ("sales_invoice", "purchase_invoice", "payment_receipt")
SUPPORTED_TYPES = INVOICE_TYPES + ("bank_statement", "financial_register")

def to_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError,ValueError):
        return None

def to_money(number):
    if number is None:
        return None
    return Decimal(str(round(number,2)))

def run_checks(doc_type,data):
    if doc_type in INVOICE_TYPES:
        return check_invoice(data)
    if doc_type == "bank_statement":
        return check_bank_statement(data)
    if doc_type == "financial_register":
        return check_register(data)
    return []

def is_missing(problem):
    return problem["message"].startswith(("Could not", "No "))

def judge(problems, flagged, approved, anomaly=False):
    if any(not is_missing(p) for p in problems):
        return "calc_error"
    if approved:
        return "valid"
    if problems or flagged or anomaly:
        return "review"
    return "valid"

def summarize(doc_type,data,filename):
    if doc_type in INVOICE_TYPES:
        return {"txn_date":to_date(data.get("date")), "party":data.get("party"),
                "reference":data.get("number"), "recorded_sum":to_money(data.get("total"))}

    if doc_type == "bank_statement":
        rows = data.get("transactions", [])
        return {"txn_date": to_date(rows[0]["date"]) if rows else None, "party": "Bank statement",
                "reference": filename, "recorded_sum": to_money(data.get("closing_balance"))}
    rows = data.get("rows", [])
    return {"txn_date": None, "party": filename, "reference": f"{len(rows)} rows", "recorded_sum": None}

def breakdown(doc_type, data):

    if doc_type in INVOICE_TYPES:
        items = data.get("line_items", [])
        items_sum = round(sum(i["amount"] or 0 for i in items), 2)
        subtotal = items_sum if items else (data.get("subtotal") or 0)
        tax = data.get("tax") or 0
        expected = round(subtotal + tax, 2)
        stated = data.get("total") or 0
        label = "Calculated expected total"
        parts = {"items": items, "subtotal": subtotal, "tax": tax}
    elif doc_type == "bank_statement":
        rows = data.get("transactions", [])
        credits = round(sum(r["credit"] or 0 for r in rows), 2)
        debits = round(sum(r["debit"] or 0 for r in rows), 2)
        opening = data.get("opening_balance") or 0
        expected = round(opening + credits - debits, 2)
        stated = data.get("closing_balance") or 0
        label = "Opening + money in - money out"
        parts = {"opening_balance": opening, "money_in": credits, "money_out": debits, "row_count": len(rows)}
    else:
        return {"row_count": len(data.get("rows", [])), "columns": data.get("headers", [])}
    variance = round(stated - expected, 2)
    return {**parts, "label": label, "expected_total": expected, "stated_total": stated, "variance": variance,
            "variance_pct": round(variance / expected * 100, 2) if expected else 0.0}

def override_total(doc_type,data):
    data=dict(data)

    if doc_type in INVOICE_TYPES:
        data["total"]=breakdown(doc_type,data)["expected_total"]
    elif doc_type=="bank_statement":
        balances=[r["balance"] for r in data.get("transactions", []) if r["balance"] is not None]
        if balances:
            data["closing_balance"] = balances[-1]
    return data


