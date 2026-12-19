from fastapi import APIRouter, File, UploadFile, HTTPException

from backend.app.api.deps import CurrentUser
from backend.app.api.uploads import sniff_image
from backend.app.core.config import get_settings
from backend.app.scanner.barcode import extract_barcode
from backend.app.scanner.ocr import extract_text
from backend.app.scanner.parser import candidate_product_fields


router = APIRouter(prefix="/api/v1/scanner", tags=["scanner"])


@router.post("/inspect")
async def inspect_product(image: UploadFile = File(...), user: CurrentUser = None):
    settings = get_settings()
    image_bytes = await image.read(settings.max_upload_bytes + 1)
    if len(image_bytes) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="The product image exceeds the configured size limit")
    if sniff_image(image_bytes) is None:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP image")
    barcode = extract_barcode(image_bytes)
    text, provider = extract_text(image_bytes)
    parsed = candidate_product_fields(text)
    return {"barcode": barcode or parsed["barcode"], "ocr_provider": provider, "ocr_status": provider if provider == "OCR_UNAVAILABLE" else "OK", "text": text, "candidate": parsed, "message": "Confirm the candidate before saving it to your products."}