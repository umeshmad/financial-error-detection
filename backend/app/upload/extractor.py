import io
import re
from datetime import date as dt_date, timedelta

import pdfplumber  # reads tables inside PDFs

from .fields import check_receipt, add_invoice_fields, add_receipt_fields, first_party_line, normalize_type, type_from_title
from .helpers import DATE_PATTERN, clean_date, clean_number
from .pdf_text import read_file



# Small tools


def get_lines(text):
    """Split text into lines and remove empty ones."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def numbers_in_line(line):
    """Find all numbers in a line:  'VAT 18%  225.00' -> [225.0]"""
    line = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", line)  # ignore percentages
    found = re.findall(r"\(?-?\d[\d.,]*\d\)?|\d", line)
    numbers = [clean_number(item) for item in found]
    return [n for n in numbers if n is not None]


def find_amount(lines, labels, exclude=None):
    """
    Look for a line containing a label (like 'grand total') and return the
    last number on that line. 'labels' are tried in order (best label first).
    """
    for label in labels:
        answer = None
        for i, line in enumerate(lines):
            lower = line.lower()
            if not re.search(label, lower):
                continue
            if exclude and re.search(exclude, lower):
                continue

            # remove the label itself, then read the numbers that are left
            numbers = numbers_in_line(re.sub(label, " ", lower, count=1))
            if not numbers and i + 1 < len(lines):  # value might be on the next line
                numbers = numbers_in_line(lines[i + 1])
            if numbers:
                answer = numbers[-1]  # keep the LAST match (usually the bottom of the page)
        if answer is not None:
            return answer
    return None



# What kind of document is it?


# Words to look for and how many points they add.
# If two types tie, the one listed first wins, so a plain "invoice" counts as a sales invoice.
KEYWORDS = {
    "bank_statement": {"statement of account": 3, "account statement": 3, "bank statement": 3,
                       "opening balance": 2, "closing balance": 2, "withdrawal": 1,
                       "deposit": 1, "debit": 1, "credit": 1},
    "financial_register": {"register": 3, "ledger": 3, "journal": 3, "day book": 3, "cash book": 3},
    "payment_receipt": {"payment receipt": 4, "official receipt": 4, "receipt": 3,
                        "received with thanks": 3, "payment received": 3, "received from": 2},
    "sales_invoice": {"sales invoice": 4, "tax invoice": 3, "invoice to": 2,
                      "bill to": 2, "customer": 2, "invoice": 1},
    "purchase_invoice": {"purchase invoice": 4, "supplier invoice": 4, "supplier": 2,
                         "vendor": 2, "bill from": 2, "invoice": 1},
}


def detect_document_type(text):
    """Look at the title first, then add up the points for each type and return the winner."""
    title_type = type_from_title(text)
    if title_type:
        return title_type
    text = text.lower()
    best_type = "unknown"
    best_score = 0
    for doc_type, words in KEYWORDS.items():
        score = sum(points for word, points in words.items() if word in text)
        if score > best_score:
            best_type, best_score = doc_type, score
    return best_type



# Invoices and receipts


def extract_invoice(text):
    lines = get_lines(text)

    # Invoice number: the words "Invoice No" followed by something with a digit
    match = re.search(
        r"(?:invoice|inv|receipt|voucher|bill)[ \t]*(?:no|number|num|#)\.?[ \t]*[:#\-]?[ \t]*"
        r"((?=[A-Z0-9\-/]*\d)[A-Z0-9][A-Z0-9\-/]+)", text, re.I)
    number = match.group(1) if match else None

    # Date: "Date: 05/03/2024" first, otherwise the first date we can find
    match = re.search(r"date[ \t]*[:\-]?[ \t]*(" + DATE_PATTERN + ")", text, re.I) \
        or re.search("(" + DATE_PATTERN + ")", text)
    date = clean_date(match.group(1)) if match else None

    # Customer / supplier name: the text after "Bill To", "Supplier", etc.
    party = first_party_line(lines)  # default: first non-title line (usually the company name)
    for i, line in enumerate(lines):
        match = re.match(r"^(bill(?:ed)? to|invoice to|customer|supplier|vendor|sold to|"
                         r"received from|paid by)\b[ \t]*[:\-]?[ \t]*(.*)$", line, re.I)
        if match:
            if match.group(2).strip():
                party = match.group(2).strip()
            elif i + 1 < len(lines):
                party = lines[i + 1]
            break

    # Currency
    match = re.search(r"\b(LKR|USD|EUR|GBP|INR|AUD|SGD|AED)\b|\b(Rs)\b\.?", text, re.I)
    currency = match.group(0).upper().strip(".") if match else None

    # Line items: lines that look like  "Widget A   2   500.00   1,000.00"
    items = []
    for line in lines:
        match = re.match(r"^(.*?[A-Za-z].*?)\s+(\d+(?:\.\d+)?)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})$", line)
        if match:
            desc = match.group(1).strip()
            if not desc or re.match(r"^(?:sub[\s-]*total|grand\s*total|total|discount|vat|tax|gst|nbt|amount\s*due|balance\s*due)\b", desc, re.I):
                continue
            items.append({
                "description": desc,
                "qty": clean_number(match.group(2)),
                "unit_price": clean_number(match.group(3)),
                "amount": clean_number(match.group(4)),
            })

    return {
        "number": number,
        "date": date,
        "party": party,
        "currency": currency,
        "line_items": items,
        "subtotal": find_amount(lines, [r"sub[\s-]*total"]),
        "discount": find_amount(lines, [r"\bdiscount\b"]),
        "discount_rate": (
            round(float(m.group(1)) / 100, 4)
            if (m := re.search(r"discount[^\n\d%]{0,15}\(?(\d+(?:\.\d+)?)\s*%", text, re.I))
            else None
        ),
        "payment_terms_days": (
            int(m.group(1))
            if (m := re.search(r"\bnet[ \t]+(\d+)\b", text, re.I))
            else None
        ),
        "tax": find_amount(lines, [r"\b(?:vat|gst|nbt|sales tax|tax)\b"],
                           exclude=r"invoice|\b(?:no|number|reg|registration|tin|id)\b"),
        "total": find_amount(lines, [r"grand\s*total", r"(?:total|balance)\s*(?:amount\s*)?due",
                                     r"amount\s*due", r"net\s*total|total\s*amount|amount\s*paid",
                                     r"\btotal\b"], exclude=r"sub[\s-]*total"),
    }


def check_invoice(data):
    """Check the maths. Returns a list of problems (empty list = all good)."""
    problems = []

    for field in ("number", "date", "total"):
        if not data[field]:
            problems.append({"field": field, "message": f"Could not find '{field}'"})

    items_sum = round(sum(i["amount"] for i in data["line_items"] if i["amount"] is not None), 2)
    subtotal, tax, total = data["subtotal"], data["tax"], data["total"]
    discount = data.get("discount") or 0

    for item in data["line_items"]:
        qty, price, amount = item.get("qty"), item.get("unit_price"), item.get("amount")
        if qty is not None and price is not None and amount is not None:
            expected_line = round(qty * price, 2)
            if abs(expected_line - amount) > 0.01:
                desc = item.get("description") or "Line item"
                problems.append({"field": "line_items",
                                 "message": f"{desc}: {qty} × {price} = {expected_line}, but amount says {amount}"})

    # abs(a - b) > 0.01 means "the two numbers are not equal"
    if data["line_items"] and subtotal is not None and abs(items_sum - subtotal) > 0.01:
        problems.append({"field": "subtotal",
                         "message": f"Line items add up to {items_sum}, but subtotal says {subtotal}"})

    corrected_subtotal = round(sum(
        (i["qty"] * i["unit_price"] if i.get("qty") is not None and i.get("unit_price") is not None else (i.get("amount") or 0))
        for i in data["line_items"]
    ), 2) if data["line_items"] else subtotal

    expected_disc = discount
    if corrected_subtotal is not None and data.get("discount_rate") is not None and discount:
        expected_disc = round(corrected_subtotal * data["discount_rate"], 2)
        if abs(expected_disc - discount) > 0.01:
            pct = round(data["discount_rate"] * 100, 2)
            problems.append({"field": "discount",
                             "message": f"Discount ({pct}%) on {corrected_subtotal} = {expected_disc}, but discount says {discount}"})

    vat_rates = [r for r in (data.get("vat_rates") or []) if r is not None]
    if corrected_subtotal is not None and vat_rates and tax is not None:
        taxable = round(corrected_subtotal - expected_disc, 2)
        expected_tax = round(taxable * vat_rates[0], 2)
        if abs(expected_tax - tax) > 0.01:
            pct = round(vat_rates[0] * 100, 2)
            problems.append({"field": "tax",
                             "message": f"VAT ({pct}%) on {taxable} = {expected_tax}, but VAT says {tax}"})

    if subtotal is not None and tax is not None and total is not None:
        expected_total = round(subtotal - discount + tax, 2)
        if abs(expected_total - total) > 0.01:
            if discount:
                msg = f"Subtotal {subtotal} - discount {discount} + tax {tax} = {expected_total}, but total says {total}"
            else:
                msg = f"Subtotal {subtotal} + tax {tax} = {expected_total}, but total says {total}"
            problems.append({"field": "total", "message": msg})

    if data.get("date") and data.get("due_date"):
        if data["due_date"] < data["date"]:
            problems.append({"field": "due_date",
                             "message": f"Due date {data['due_date']} is before invoice date {data['date']}"})
        elif data.get("payment_terms_days") is not None:
            try:
                expected_due = (dt_date.fromisoformat(data["date"]) + timedelta(days=data["payment_terms_days"])).isoformat()
                if data["due_date"] != expected_due:
                    problems.append({"field": "due_date",
                                     "message": f"Payment terms Net {data['payment_terms_days']} on {data['date']} give due date {expected_due}, but due date says {data['due_date']}"})
            except ValueError:
                pass

    return problems



# Bank statements
#
# Try tables first, which work best for PDFs with columns. If that finds nothing,
# read the text lines instead, which also works for scans.


# Banks use different names for these columns. These are the names we use.
COLUMN_NAMES = {
    "date": ["date", "txn date", "transaction date", "value date", "posting date"],
    "description": ["description", "particulars", "narration", "details", "remarks", "transaction"],
    "debit": ["debit", "withdrawal", "withdrawals", "dr", "paid out", "money out"],
    "credit": ["credit", "deposit", "deposits", "cr", "paid in", "money in"],
    "balance": ["balance", "running balance"],
    "amount": ["amount"],  # Some banks use one amount column (negative means money out).
}

# These settings help find tables without drawn lines by using the text spacing.
NO_LINES_SETTINGS = {"vertical_strategy": "text", "horizontal_strategy": "text"}


def find_columns(cells):
    """
    Look at one table row. If it is the header row (Date | Description | Debit ...),
    return which column number is which, e.g. {"date": 0, "debit": 2, "balance": 4}.
    If it is not a header row, return None.
    """
    columns = {}
    for index, cell in enumerate(cells):
        cell = re.sub(r"\(.*?\)", "", cell.lower()).strip()  # "Debit (LKR)" -> "debit"
        for key, names in COLUMN_NAMES.items():
            if key in columns:
                continue
            if any(cell == name or cell.startswith(name + " ") for name in names):
                columns[key] = index
                break

    has_money_columns = "debit" in columns or "credit" in columns or "amount" in columns
    if "date" in columns and "balance" in columns and has_money_columns:
        return columns
    return None


def read_bank_tables(file_bytes, table_settings=None):
    """Read transactions from the tables inside a PDF."""
    transactions = []
    columns = None  # remembered, so tables on page 2, 3... without a header still work

    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables(table_settings):
                for row in table:
                    cells = [re.sub(r"\s+", " ", cell or "").strip() for cell in row]

                    header = find_columns(cells)
                    if header:  # this row is the header, remember the columns
                        columns = header
                        continue
                    if columns is None or len(cells) <= max(columns.values()):
                        continue

                    date = clean_date(cells[columns["date"]])

                    if date is None:
                        # No date: maybe the description wrapped onto a second line
                        if transactions and "description" in columns and cells[columns["description"]]:
                            transactions[-1]["description"] += " " + cells[columns["description"]]
                        continue

                    debit = credit = None
                    if "amount" in columns and "debit" not in columns and "credit" not in columns:
                        amount = clean_number(cells[columns["amount"]])
                        if amount is not None:
                            debit, credit = (abs(amount), None) if amount < 0 else (None, amount)
                    else:
                        if "debit" in columns:
                            debit = clean_number(cells[columns["debit"]])
                        if "credit" in columns:
                            credit = clean_number(cells[columns["credit"]])
                        debit = abs(debit) if debit is not None else None
                        credit = abs(credit) if credit is not None else None

                    transactions.append({
                        "date": date,
                        "description": cells[columns["description"]] if "description" in columns else "",
                        "debit": debit,
                        "credit": credit,
                        "balance": clean_number(cells[columns["balance"]]),
                    })
    return transactions


def read_bank_text(lines, opening):
    """
    Read transactions from plain text lines like:
        01/03/2024  Salary deposit  5,000.00  15,000.00
        ^date       ^description    ^amount   ^balance
    """
    transactions = []
    previous_balance = opening

    for line in lines:
        match = re.match(r"^(" + DATE_PATTERN + r")\s+(.*)$", line)  # line must start with a date
        if not match:
            continue
        date = clean_date(match.group(1))
        rest = match.group(2)

        amounts = list(re.finditer(r"\(?-?[\d,]+\.\d{2}\)?(?:\s?(?:CR|DR))?", rest, re.I))
        if not date or len(amounts) < 2:
            continue

        amount = abs(clean_number(amounts[-2].group()))  # second-to-last number = the amount
        balance = clean_number(amounts[-1].group())  # last number = balance after it
        description = rest[:amounts[-2].start()].strip()

        # Money in or out? If the balance went UP, it's a credit (money in).
        if previous_balance is not None:
            is_credit = balance > previous_balance
        else:
            is_credit = bool(re.search(r"deposit|credit|salary|refund|interest", description, re.I))

        transactions.append({
            "date": date,
            "description": description,
            "debit": None if is_credit else amount,
            "credit": amount if is_credit else None,
            "balance": balance,
        })
        previous_balance = balance

    return transactions


def extract_bank_statement(text, file_bytes=None, filename=""):
    lines = get_lines(text)
    opening = find_amount(lines, [r"opening\s*balance", r"balance\s*b/f", r"brought forward"])
    closing = find_amount(lines, [r"closing\s*balance", r"balance\s*c/f", r"carried forward"])

    # Keep each result as a candidate, then choose the best one.
    candidates = []

    # Tables only work with PDFs, not scans or photos.
    if file_bytes and filename.lower().endswith(".pdf"):
        for settings in (None, NO_LINES_SETTINGS):  # Try drawn lines first, then spacing.
            try:
                rows = read_bank_tables(file_bytes, settings)
            except Exception:
                rows = []  # A table problem should not stop the upload.
            if rows:
                candidates.append(("table", rows))
                break

    # This also works for scans because OCR gives us text.
    rows = read_bank_text(lines, opening)
    if rows:
        candidates.append(("text", rows))

    if not candidates:
        return {"opening_balance": opening, "closing_balance": closing,
                "read_method": "none", "transactions": []}

    # Choose the candidate with the fewest balance problems.
    # If they tie, keep the first one, so tables are preferred.
    best = None
    for method, rows in candidates:
        result = {"opening_balance": opening, "closing_balance": closing,
                  "read_method": method, "transactions": rows}
        result["_problem_count"] = len(check_bank_statement(result))
        if best is None or result["_problem_count"] < best["_problem_count"]:
            best = result
    del best["_problem_count"]
    return best


def check_bank_statement(data):
    problems = []
    rows = data["transactions"]
    if not rows:
        return [{"field": "transactions", "message": "No transactions found"}]

    # Check that each balance matches the previous balance plus money in minus money out.
    previous = data["opening_balance"]
    for number, row in enumerate(rows, start=1):
        if row["balance"] is None:
            problems.append({"field": f"row {number}", "message": f"{row['date']}: balance is missing"})
            continue
        if previous is not None:
            expected = round(previous + (row["credit"] or 0) - (row["debit"] or 0), 2)
            if abs(expected - row["balance"]) > 0.01:
                problems.append({"field": f"row {number}",
                                 "message": f"{row['date']} {row['description'][:30]}: expected balance "
                                            f"{expected}, statement shows {row['balance']}"})
        previous = row["balance"]
        if len(problems) >= 10:  # don't flood the screen
            break

    # Check that the last balance matches the statement's closing balance.
    last_balance = next((r["balance"] for r in reversed(rows) if r["balance"] is not None), None)
    if data["closing_balance"] is not None and last_balance is not None \
            and abs(last_balance - data["closing_balance"]) > 0.01:
        problems.append({"field": "closing_balance",
                         "message": f"Last row balance {last_balance} does not match "
                                    f"closing balance {data['closing_balance']}"})
    return problems



# Financial registers (big tables)


def extract_register(file_bytes, filename):
    headers = []
    rows = []

    if filename.lower().endswith(".pdf"):
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:  # open from memory
            for page in pdf.pages:
                for table in page.extract_tables():
                    for row in table:
                        cells = [(cell or "").strip() for cell in row]
                        if not any(cells):
                            continue  # skip empty rows
                        if not headers:
                            headers = cells  # first row = column names
                        elif cells != headers:  # skip repeated header rows on later pages
                            rows.append(cells)

    return {"headers": headers, "rows": rows}


def check_register(data):
    if not data["rows"]:
        return [{"field": "rows", "message": "No table rows found"}]
    return []

# This is the main function your API calls.

def extract_document(file_bytes, filename, document_type=None):
    # Get the text.
    text, methods = read_file(file_bytes, filename)

    # Find the type unless the user already gave it to us (the upload screen sends short names like sales_inv).
    document_type = normalize_type(document_type)
    if not document_type:
        document_type = detect_document_type(text)

    # Extract the fields, then check them.
    if document_type == "payment_receipt":
        data = add_receipt_fields(extract_invoice(text), text)
        problems = check_invoice(data) + check_receipt(data)
    elif document_type in ("sales_invoice", "purchase_invoice"):
        data = add_invoice_fields(extract_invoice(text), text, file_bytes, filename, document_type)
        problems = check_invoice(data)
    elif document_type == "bank_statement":
        data = extract_bank_statement(text, file_bytes, filename)
        problems = check_bank_statement(data)
    elif document_type == "financial_register":
        data = extract_register(file_bytes, filename)
        problems = check_register(data)
    else:
        data = {}
        problems = [{"field": "document_type", "message": "Could not identify the document type"}]

    return {
        "document_type": document_type,
        "status": "needs_review" if problems else "extracted",
        "problems": problems,
        "data": data,
        "pages_read_by": methods,  # e.g. ["text", "ocr"]
        "raw_text": text,  # handy for debugging
    }