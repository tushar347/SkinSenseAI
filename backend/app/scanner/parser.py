import re


def candidate_product_fields(text: str) -> dict[str, str | None]:
    cleaned = " ".join(text.split())
    barcode = re.search(r"\b\d{8,14}\b", cleaned)
    return {"raw_text": cleaned, "barcode": barcode.group(0) if barcode else None, "candidate_name": cleaned[:180] or None}