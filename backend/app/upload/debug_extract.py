# debug_extract.py  (NEW FILE)  ->  backend/app/upload/debug_extract.py
# Shows what the extractor reads from ONE pdf. Use it when a field comes out empty (None).
#   docker compose exec backend python -m app.upload.debug_extract /code/uploads/<file>.pdf
#   (optional 2nd argument forces the type: sales_invoice | purchase_invoice | payment_receipt)
import json
import os
import sys
from .extractor import extract_document
def main():
    path = sys.argv[1]
    forced_type = sys.argv[2] if len(sys.argv) > 2 else None
    with open(path, "rb") as file:
        file_bytes = file.read()
    result = extract_document(file_bytes, os.path.basename(path), forced_type)
    print("===== TEXT THE EXTRACTOR SEES =====")
    print(result["raw_text"])
    print("===== DETECTED TYPE:", result["document_type"], "=====")
    print(json.dumps(result["data"], indent=2, default=str))
    empty = [key for key, value in result["data"].items() if value in (None, [], "")]
    print("===== EMPTY FIELDS:", empty)
    print("===== PROBLEMS:", result["problems"])
if __name__ == "__main__":
    main()
