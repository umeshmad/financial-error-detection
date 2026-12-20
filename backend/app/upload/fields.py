# fields.py  (NEW FILE)  ->  backend/app/upload/fields.py
# Reads the EXTRA details the doc-type models need (due date, PO number, TIN, bank account,
# line-item table, receipt balances ...). extractor.py still reads the basics; this file adds the rest.
import io
import re
import pdfplumber
from .helpers import DATE_PATTERN, clean_date, clean_number
# The standard VAT rate. A line with any other non-zero rate is flagged as a bad VAT rate.
STANDARD_VAT_RATE = 0.18
# ---------- 1. document type names ----------
# The upload screen sends short names (sales_inv ...). This turns them into the names the backend uses.
TYPE_ALIASES = {
    "sales_inv": "sales_invoice",
    "sales_invoice": "sales_invoice",
    "purch_inv": "purchase_invoice",
    "purchase_inv": "purchase_invoice",
    "purchase_invoice": "purchase_invoice",
    "supplier_invoice": "purchase_invoice",
    "payment_rec": "payment_receipt",
    "payment_record": "payment_receipt",
    "payment_receipt": "payment_receipt",
    "bank_statement": "bank_statement",
    "financial_register": "financial_register",
}
def normalize_type(document_type):
    # returns None for "auto", "other" or anything unknown, so the type is detected from the text
    if not document_type:
        return None
    return TYPE_ALIASES.get(str(document_type).strip().lower())
def type_from_title(text):
    # The title at the top of the page is the strongest clue, so look there first.
    lines = [line.strip().lower() for line in text.splitlines() if line.strip()]
    top = " | ".join(lines[:8])
    if re.search(r"payment receipt|official receipt|receipt voucher", top):
        return "payment_receipt"
    if any(re.match(r"^\W*receipt\W*$", line) for line in lines[:4]):
        return "payment_receipt"
    if re.search(r"supplier invoice|purchase invoice|vendor invoice|vendor bill", top):
        return "purchase_invoice"
    if re.search(r"sales invoice|customer invoice", top):
        return "sales_invoice"
    if re.search(r"bank statement|statement of account|account statement", top):
        return "bank_statement"
    return None
# ---------- 2. small search tools ----------
# A code like INV-001-00008 or SI-589015: letters, digits, dashes, and at least one digit.
TOKEN = r"(?=[A-Z0-9\-/]*\d)[A-Z0-9][A-Z0-9\-/]*"
def find_value(text, labels, value_pattern):
    # Try each label in order. Return the value that follows the first label that matches.
    for label in labels:
        match = re.search("(?:" + label + r")[ \t]*[:#\-]?[ \t]*(" + value_pattern + ")", text, re.I)
        if match:
            return match.group(1).strip()
    return None
def find_date(text, labels):
    value = find_value(text, labels, DATE_PATTERN)
    return clean_date(value) if value else None
def find_prefixed(text, prefixes, label, value_pattern):
    # Look for "customer TIN" first, then plain "TIN". Returns (label_is_on_the_page, value_or_None).
    for prefix in prefixes:
        pattern = prefix + r"[ \t]*(?:" + label + ")"
        if re.search(pattern, text, re.I):
            return True, find_value(text, [pattern], value_pattern)
    if re.search(label, text, re.I):
        return True, find_value(text, [label], value_pattern)
    return False, None
def cut_at_next_label(text):
    # two-column pages put two fields on one row: "Alpha Traders Invoice No: INV-1" -> "Alpha Traders"
    parts = re.split(r"\s+(?:invoice|inv|receipt|date|due|po|p\.o|tin|vat|ref|customer|supplier|account|currency|terms|payment)\b", text, maxsplit=1, flags=re.I)
    return parts[0].strip()
def first_party_line(lines):
    title_re = re.compile(
        r"^(?:(?:sales|purchase|tax|commercial|proforma|official|original|duplicate|copy)\s+)*"
        r"(?:invoice|receipt|bill|credit\s+note|debit\s+note|quotation|estimate|statement(?:\s+of\s+account)?)$",
        re.I,
    )
    for line in lines:
        if not title_re.match(line.strip()):
            return line
    return lines[0] if lines else None


def find_party(lines, label_words):
    # Finds the customer / supplier NAME (and skips "Customer ID: ..." style lines).
    for index, line in enumerate(lines):
        match = re.match(r"^(" + label_words + r")\b[ \t]*(?:name)?[ \t]*[:\-]?[ \t]*(.*)$", line, re.I)
        if not match:
            continue
        rest = match.group(2).strip()
        if re.match(r"(?:id|code|no|number|tin|vat|account|a/c|address|tel|phone|email)\b", rest, re.I):
            continue
        if rest:
            return cut_at_next_label(rest)
        if index + 1 < len(lines):
            return lines[index + 1]
    return None
def to_rate(value):
    # 18 or 18% -> 0.18 ; 0.18 stays 0.18
    number = clean_number(value)
    if number is None:
        return None
    return round(number / 100, 4) if number > 1 else round(number, 4)
# ---------- 3. the line-item table (invoices) ----------
# Keys are in the order they are tried, so "vat amount" is not mistaken for "vat rate".
LINE_COLUMNS = {
    "item_code": ["item code", "item no", "item id", "product code", "part no", "sku", "code"],
    "description": ["description", "item description", "particulars", "details", "product", "item", "name"],
    "qty": ["qty", "quantity", "units"],
    "unit_price": ["unit price", "unit cost", "price", "rate"],
    "discount": ["discount %", "disc %", "discount", "disc"],
    "vat_amount": ["vat amount", "tax amount", "vat amt", "tax amt"],
    "vat_rate": ["vat %", "vat rate", "tax %", "tax rate", "gst %", "vat", "tax"],
    "line_total": ["line total", "total incl vat", "total incl. vat", "amount incl vat", "gross amount", "gross", "total"],
    "net": ["net amount", "net total", "net", "taxable amount", "line amount", "line value", "value", "amount"],
    "line_no": ["line no", "line", "no", "no.", "#", "s/n", "sl", "sr"],
}
NO_LINES_SETTINGS = {"vertical_strategy": "text", "horizontal_strategy": "text"}
def find_line_columns(cells):
    # If this table row is the header row, return {"qty": 3, "unit_price": 4, ...}. Otherwise None.
    columns = {}
    for index, cell in enumerate(cells):
        cell = re.sub(r"\(.*?\)", "", cell.lower()).strip()
        for key, names in LINE_COLUMNS.items():
            if key in columns:
                continue
            if any(cell == name or cell.startswith(name + " ") for name in names):
                columns[key] = index
                break
    if "qty" in columns and "unit_price" in columns and ("net" in columns or "line_total" in columns):
        return columns
    return None
def cell_number(cells, columns, key):
    if key not in columns or columns[key] >= len(cells):
        return None
    return clean_number(cells[columns[key]])
def cell_text(cells, columns, key):
    if key not in columns or columns[key] >= len(cells):
        return None
    return cells[columns[key]].strip() or None
def read_line_tables(file_bytes, settings=None):
    items = []
    columns = None
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables(settings):
                for row in table:
                    cells = [re.sub(r"\s+", " ", cell or "").strip() for cell in row]
                    header = find_line_columns(cells)
                    if header:
                        columns = header
                        continue
                    if columns is None:
                        continue
                    first = " ".join(cells[:2]).lower()
                    row_text = " ".join(c for c in cells if c).lower()
                    if re.search(r"sub[\s-]*total|grand\s*total|total\s*(?:vat|tax|due|amount)|amount\s*due|balance\s*due", row_text):
                        continue
                    if re.search(r"\b(?:vat|tax|gst|nbt)\s*\(\s*\d+(?:\.\d+)?\s*%\s*\)", row_text):
                        continue
                    if re.match(r"^(?:total|discount|vat|tax)\b", first):
                        continue
                    description = cell_text(cells, columns, "description")
                    if not description:
                        continue
                    qty = cell_number(cells, columns, "qty")
                    price = cell_number(cells, columns, "unit_price")
                    net = cell_number(cells, columns, "net")
                    line_total = cell_number(cells, columns, "line_total")
                    if qty is None and price is None:
                        continue
                    rate = to_rate(cells[columns["vat_rate"]]) if "vat_rate" in columns and columns["vat_rate"] < len(cells) else None
                    vat_amount = cell_number(cells, columns, "vat_amount")
                    if net is None and line_total is not None:
                        net = round(line_total / (1 + rate), 2) if rate else line_total
                    if line_total is None and net is not None:
                        if vat_amount is not None:
                            line_total = round(net + vat_amount, 2)
                        elif rate is not None:
                            line_total = round(net * (1 + rate), 2)
                    items.append({
                        "line_no": cell_text(cells, columns, "line_no"),
                        "item_code": cell_text(cells, columns, "item_code"),
                        "description": description,
                        "qty": qty,
                        "unit_price": price,
                        "discount_pct": cell_number(cells, columns, "discount"),
                        "amount": net,
                        "vat_rate": rate,
                        "line_total": line_total,
                    })
    return items
def read_line_items(file_bytes, filename):
    # Tables only exist in real PDFs. Try drawn lines first, then text spacing.
    if not file_bytes or not filename.lower().endswith(".pdf"):
        return []
    for settings in (None, NO_LINES_SETTINGS):
        try:
            items = read_line_tables(file_bytes, settings)
        except Exception:
            items = []
        if items:
            return items
    return []
# ---------- 4. invoices (sales + purchase) ----------
def add_invoice_fields(base, text, file_bytes, filename, doc_type):
    # 'base' is what extract_invoice() already found. We copy it and add the extra fields.
    data = dict(base)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    is_sales = doc_type == "sales_invoice"
    # dates
    data["date"] = find_date(text, [r"invoice[ \t]*date", r"date[ \t]*of[ \t]*issue", r"issue[ \t]*date", r"(?<!due )\bdate\b"]) or base.get("date")
    data["due_date"] = find_date(text, [r"due[ \t]*date", r"payment[ \t]*due(?:[ \t]*date)?", r"due[ \t]*on"])
    # invoice number: a supplier invoice may print both "Invoice No" and "Supplier Invoice No"
    number = find_value(text, [r"(?:supplier|vendor)[ \t]*invoice[ \t]*(?:no|number|num|#)\b\.?"], TOKEN) if not is_sales else None
    data["number"] = number or base.get("number")
    # party name and party id (always extract the supplier/vendor, not the customer)
    party = find_party(lines, r"supplier|vendor|bill[ \t]*from|supplied[ \t]*by") or first_party_line(lines)
    if is_sales:
        party_id = find_value(text, [r"(?:supplier|vendor|customer)[ \t]*(?:id|code|no|number)\b\.?"], TOKEN)
        prefixes = [r"supplier", r"vendor", r"customer", r"buyer"]
    else:
        party_id = find_value(text, [r"(?:supplier|vendor)[ \t]*(?:id|code|no|number)\b\.?"], TOKEN)
        prefixes = [r"supplier", r"vendor"]
    data["party"] = party or base.get("party")
    data["party_id"] = party_id
    # PO number: label on the page but empty -> po_missing = 1
    po_label = r"\bp\.?o\.?[ \t]*(?:no|number|num|#|ref(?:erence)?)\b\.?|\bpurchase[ \t]*order(?:[ \t]*(?:no|number|num|#))?\b\.?|\bp\.?o\.?[ \t]*:"
    po_value = find_value(text, [po_label], TOKEN)
    data["po_number"] = po_value
    if po_value:
        data["po_missing"] = 0.0
    elif re.search(po_label, text, re.I):
        data["po_missing"] = 1.0
    else:
        data["po_missing"] = None
    # tax ids: TIN must have 9 digits and a VAT number must be present
    tin_label = r"\b(?:tin|tax[ \t]*id(?:entification)?(?:[ \t]*(?:no|number))?)\b\.?"
    vat_label = r"\bvat[ \t]*(?:reg(?:istration)?[ \t]*)?(?:no|number|num|#)\b\.?"
    tin_present, tin_value = find_prefixed(text, prefixes, tin_label, r"\d[\d\-]*\d")
    vat_present, vat_value = find_prefixed(text, prefixes, vat_label, TOKEN)
    data["tin"] = tin_value
    data["vat_no"] = vat_value
    if not tin_present and not vat_present:
        data["tax_id_invalid"] = None
    else:
        bad_tin = tin_present and len(re.sub(r"\D", "", tin_value or "")) != 9
        bad_vat = vat_present and not vat_value
        data["tax_id_invalid"] = 1.0 if (bad_tin or bad_vat) else 0.0
    # supplier bank account (only purchase invoices)
    if not is_sales:
        account = find_value(text, [r"(?:supplier[ \t]*)?(?:bank[ \t]*)?(?:account|a/c|acc)[ \t]*(?:no|number|num|#)\b\.?"], TOKEN)
        data["account_no"] = account
    # line items: use the real table if there is one, otherwise keep the old simple reading
    items = read_line_items(file_bytes, filename)
    if items:
        data["line_items"] = items
    else:
        data["line_items"] = [dict(item, item_code=None, discount_pct=None, vat_rate=None, line_total=None, line_no=None) for item in base.get("line_items", [])]
    # VAT rates printed on the lines (or, if there is no VAT column, the "VAT (18%)" label)
    rates = [item["vat_rate"] for item in data["line_items"] if item.get("vat_rate") is not None]
    if not rates:
        match = re.search(r"(?:vat|tax)[^\n\d%]{0,15}\(?(\d+(?:\.\d+)?)\s*%", text, re.I)
        if match:
            rates = [to_rate(match.group(1))]
    data["vat_rates"] = rates
    return data
# ---------- 5. payment receipts ----------
def add_receipt_fields(base, text):
    data = dict(base)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # numbers and dates
    data["number"] = find_value(text, [r"receipt[ \t]*(?:no|number|num|#)\b\.?"], TOKEN) or base.get("number")
    data["invoice_number"] = find_value(text, [r"(?:against[ \t]*)?invoice[ \t]*(?:no|number|num|#)\b\.?", r"invoice[ \t]*ref(?:erence)?\b\.?", r"(?:for|against)[ \t]*invoice"], TOKEN)
    data["date"] = find_date(text, [r"receipt[ \t]*date", r"payment[ \t]*date", r"date[ \t]*of[ \t]*payment", r"(?<!invoice )(?<!due )\bdate\b"]) or base.get("date")
    data["invoice_date"] = find_date(text, [r"invoice[ \t]*date", r"date[ \t]*of[ \t]*invoice"])
    # customer name
    party = find_party(lines, r"received[ \t]*from|customer|paid[ \t]*by|payer")
    data["party"] = party or base.get("party")
    # money
    received = find_amount_in(lines, [r"amount\s*received", r"amount\s*paid", r"payment\s*amount", r"received\s*amount", r"paid\s*amount", r"payment\s*received"])
    data["amount_received"] = received if received is not None else base.get("total")
    data["balance_before"] = find_amount_in(lines, [r"balance\s*before", r"previous\s*balance", r"outstanding\s*before", r"balance\s*b/f", r"invoice\s*balance", r"invoice\s*(?:total|amount)", r"amount\s*due"])
    data["balance_after"] = find_amount_in(lines, [r"balance\s*after", r"remaining\s*balance", r"balance\s*remaining", r"outstanding\s*after", r"closing\s*balance", r"balance\s*c/f", r"balance\s*due", r"outstanding\s*balance"])
    # payment method (is_cash)
    method = find_value(text, [r"payment[ \t]*(?:method|mode|type)", r"paid[ \t]*(?:by|via|through)", r"method[ \t]*of[ \t]*payment"], r"[A-Za-z][A-Za-z]*(?:[ \t][A-Za-z]+)?")
    data["payment_method"] = method.lower() if method else None
    # the Transactions table shows "recorded_sum" = the amount received
    data["total"] = data["amount_received"]
    data["subtotal"] = None
    data["tax"] = None
    data["line_items"] = []
    return data
def find_amount_in(lines, labels):
    # same idea as find_amount() in extractor.py (kept here so fields.py does not import extractor.py)
    for label in labels:
        answer = None
        for index, line in enumerate(lines):
            lower = line.lower()
            if not re.search(label, lower):
                continue
            rest = re.sub(label, " ", lower, count=1)
            rest = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", rest)
            found = [clean_number(item) for item in re.findall(r"\(?-?\d[\d.,]*\d\)?|\d", rest)]
            found = [number for number in found if number is not None]
            if not found and index + 1 < len(lines):
                nxt = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", lines[index + 1])
                found = [clean_number(item) for item in re.findall(r"\(?-?\d[\d.,]*\d\)?|\d", nxt)]
                found = [number for number in found if number is not None]
            if found:
                answer = found[-1]
        if answer is not None:
            return answer
    return None
def check_receipt(data):
    problems = []
    before = data.get("balance_before")
    paid = data.get("amount_received")
    after = data.get("balance_after")
    if paid is None:
        problems.append({"field": "amount_received", "message": "Could not find 'amount_received'"})
    if before is not None and paid is not None and after is not None:
        expected = round(before - paid, 2)
        if abs(expected - after) > 0.01:
            problems.append({"field": "balance_after", "message": f"Balance before {before} - paid {paid} = {expected}, but balance after says {after}"})
    if before is not None and paid is not None and paid > before + 0.01:
        problems.append({"field": "amount_received", "message": f"Payment {paid} is more than the balance before payment {before}"})
    return problems
