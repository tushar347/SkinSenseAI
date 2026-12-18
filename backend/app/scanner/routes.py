from fastapi import APIRouter, File, UploadFile, HTTPException

from backend.app.api.deps import CurrentUser
from backend.app.scanner.barcode import extract_barcode
from backend.app.scanner.ocr import extract_text
from backend.app.scanner.parser import candidate_product_fields


router = APIRouter(prefix="/api/v1/scanner", tags=["scanner"])


@router.post("/inspect")
async def inspect_product(image: UploadFile = File(...), user: CurrentUser = None):
    if image.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP image")
    image_bytes = await image.read(10 * 1024 * 1024 + 1)
    if len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="The product image exceeds the configured size limit")
    barcode = extract_barcode(image_bytes)
    text, provider = extract_text(image_bytes)
    parsed = candidate_product_fields(text)
    return {"barcode": barcode or parsed["barcode"], "ocr_provider": provider, "ocr_status": provider if provider == "OCR_UNAVAILABLE" else "OK", "text": text, "candidate": parsed, "message": "Confirm the candidate before saving it to your products."}