# history.py  (NEW FILE)  ->  backend/app/tranasaction/history.py
# Some model inputs need OTHER documents (duplicates, a changed bank account, "is there a matching invoice?").
# While training, these came from the whole dataset. Here they come from the documents already saved in MySQL.
import math
import re
from collections import Counter
from statistics import median
from sqlalchemy import select
from .. import models
HISTORY_LIMIT = 5000      # look at the newest 5000 saved documents of a type
MIN_ITEM_HISTORY = 3      # an item needs 3 earlier prices before its "usual price" is trusted
def money(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None
def same_text(first, second):
    return str(first or "").strip().lower() == str(second or "").strip().lower()
def same_name(first, second):
    # tolerant: ignores case, spaces, dots, and allows "Alpha Traders" vs "Alpha Traders (Pvt) Ltd"
    a = re.sub(r"[^a-z0-9]", "", str(first or "").lower())
    b = re.sub(r"[^a-z0-9]", "", str(second or "").lower())
    if not a or not b:
        return True
    return a == b or a in b or b in a
def party_key(data):
    return str(data.get("party_id") or data.get("party") or "").strip().lower()
def load_documents(db, doc_types, exclude_document_id):
    query = select(models.Document.extracted).where(models.Document.document_type.in_(doc_types))
    if exclude_document_id is not None:
        query = query.where(models.Document.id != exclude_document_id)
    query = query.order_by(models.Document.id.desc()).limit(HISTORY_LIMIT)
    return [row[0] for row in db.execute(query).all() if isinstance(row[0], dict)]
def invoice_context(db, document_id, doc_type, data):
    context = {}
    types = ("sales_invoice",) if doc_type == "sales_invoice" else ("purchase_invoice", "supplier_invoice")
    old_docs = load_documents(db, types, document_id)
    key = party_key(data)
    amount = money(data.get("total"))
    same_party = [old for old in old_docs if key and party_key(old) == key]
    # 1) same supplier/customer + same total already saved -> possible duplicate
    context["same_amount_count"] = float(sum(1 for old in same_party if amount is not None and money(old.get("total")) == amount))
    if doc_type != "sales_invoice":
        # 2) how many invoices this supplier has (a brand new supplier = 1)
        context["supplier_invoice_count"] = float(1 + len(same_party))
        # 3) bank account different from the supplier's usual one
        accounts = [old.get("account_no") for old in same_party if old.get("account_no")]
        account = data.get("account_no")
        if account is not None and accounts:
            usual = Counter(accounts).most_common(1)[0][0]
            context["account_changed"] = float(account != usual)
    # 4) unit price / quantity far from the item's usual level
    prices = {}
    quantities = {}
    for old in old_docs:
        for item in old.get("line_items") or []:
            code = item.get("item_code")
            if not code:
                continue
            if item.get("unit_price") is not None:
                prices.setdefault(code, []).append(abs(item["unit_price"]))
            if item.get("qty") is not None:
                quantities.setdefault(code, []).append(abs(item["qty"]))
    price_ratios = [0.0]
    qty_ratios = [0.0]
    for item in data.get("line_items") or []:
        code = item.get("item_code")
        if not code:
            continue
        for value, seen, ratios in ((item.get("unit_price"), prices.get(code, []), price_ratios), (item.get("qty"), quantities.get(code, []), qty_ratios)):
            if value is None or len(seen) < MIN_ITEM_HISTORY:
                continue
            typical = median(seen)
            if typical > 0:
                ratios.append(abs(math.log(max(abs(value), 1e-6) / typical)))
    context["price_ratio"] = max(price_ratios)
    context["qty_ratio"] = max(qty_ratios)
    return context
def receipt_context(db, document_id, data):
    context = {}
    invoice_number = str(data.get("invoice_number") or "").strip()
    if not invoice_number:
        return context
    amount = money(data.get("amount_received"))
    receipts = load_documents(db, ("payment_receipt",), document_id)
    # 1) the same amount already paid against the same invoice -> possible duplicate payment
    if amount is not None:
        context["same_amount_count"] = float(sum(1 for old in receipts if same_text(old.get("invoice_number"), invoice_number) and money(old.get("amount_received")) == amount))
    # 2) does the invoice exist, and is it for the same customer?
    invoices = load_documents(db, ("sales_invoice",), None)
    match = next((inv for inv in invoices if same_text(inv.get("number"), invoice_number)), None)
    context["invoice_found"] = float(match is not None)
    context["customer_mismatch"] = float(match is not None and not same_name(match.get("party"), data.get("party")))
    if match is not None:
        context["invoice_date"] = match.get("date")
    return context
def build_context(db, document_id, doc_type, data):
    data = data or {}
    if doc_type == "payment_receipt":
        return receipt_context(db, document_id, data)
    if doc_type in ("sales_invoice", "purchase_invoice", "supplier_invoice"):
        return invoice_context(db, document_id, doc_type, data)
    return {}
