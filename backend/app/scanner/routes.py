"""`POST /api/v1/scanner/inspect` — one product photo, what could be read from it.

The endpoint answers three questions, and the third is the one that matters:

1. **Is there a barcode?** Decoded from the image, or recovered from the text.
2. **What text did an OCR reader produce?** With the reader's name and its
   status, so the caller can tell a real read from a mock from an absent reader.
3. **Which ingredients could be identified, and which could not?** Every token
   read from the label appears in the response, matched or not. An unmatched
   token is reported, never dropped and never corrected — see
   `backend/app/scanner/ingredients.py`.

## What this endpoint deliberately does not do

**It does not say whether the product suits the caller.** That is M3.7's
suitability engine, which reads the knowledge base with its sources and
confidences. Answering it here would mean a route deciding a verdict from an
OCR read, and the two failure modes compound: a misread ingredient name and a
verdict about the wrong substance.

**It does not persist anything.** No row, no image, no audit entry. The photo is
a product label, not the user's skin, but the parsed ingredient list is still
data about what the user owns, and no retention rule exists for it yet.

**A mock OCR result is labelled as a mock in the response.** `ocr_status` is
`OCR_MOCK` and `is_mock` is true. The mock returns no text at all, so a
development server without an OCR install cannot produce a plausible-looking
ingredient list — the failure it would otherwise cause is a user trusting a list
that no reader produced.

## The rate limit

`scanner_inspect` was declared in `LIMITS` and never called — the bucket
existed, so the limit looked enforced in the config, and it was not. It is
called now, per authenticated user, because this endpoint runs a CPU-bound
decode and, when a reader is installed, a model inference.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.uploads import sniff_image
from backend.app.core.config import get_settings
from backend.app.scanner.barcode import extract_barcode
from backend.app.scanner.ingredients import parse_ingredient_text
from backend.app.scanner.knowledge import alias_map, lookup_many
from backend.app.scanner.ocr_base import OCR_MOCK, OCR_OK, OCR_UNAVAILABLE
from backend.app.scanner.ocr_service import read_text as resolve_ocr_read

logger = logging.getLogger("skinsense.scanner")

router = APIRouter(prefix="/api/v1/scanner", tags=["scanner"])

CONFIRM_MESSAGE = (
    "Confirm the ingredients before saving them to your products. A label photo "
    "is often misread, and an unconfirmed list is not a product record."
)

# The three states a caller must be able to tell apart. Each has a sentence,
# because an empty ingredient list reads as "this product has no ingredients"
# unless something says otherwise.
_STATUS_MESSAGES = {
    OCR_OK: "The text below was read from the photo.",
    OCR_MOCK: (
        "No OCR reader is installed, so this is a development mock result and no "
        "text was read from the photo."
    ),
    OCR_UNAVAILABLE: (
        "No OCR reader is installed on this server, so no text could be read from "
        "the photo."
    ),
}


class IngredientCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw: str
    name: str
    matched: bool
    matched_name: str | None = None


class IngredientFactsResponse(BaseModel):
    """What the knowledge base knows about one matched ingredient.

    Every flag is a string from a closed vocabulary that includes `UNKNOWN`,
    because "not reviewed" and "reviewed, nothing to flag" are different
    statements and this response must be able to carry both.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    known: bool
    reviewed: bool
    function: str | None = None
    irritancy: str
    comedogenicity: str
    pregnancy_flag: str
    sensitivity_flag: str
    source: str | None = None
    confidence: str
    notes: list[str] = Field(default_factory=list)


class InspectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    barcode: str | None = None
    ocr_provider: str
    ocr_status: str
    is_mock: bool
    ocr_error: str | None = None
    text: str
    ingredients: list[IngredientCandidate] = Field(default_factory=list)
    ingredient_names: list[str] = Field(default_factory=list)
    unmatched_count: int = 0
    complete: bool = False
    may_contain: list[str] = Field(default_factory=list)
    facts: list[IngredientFactsResponse] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    status_message: str
    message: str


@router.post("/inspect", response_model=InspectResponse)
async def inspect_product(
    image: UploadFile = File(...),
    user: CurrentUser = None,
    db: DbSession = None,
):
    settings = get_settings()
    rate_limit_check("scanner_inspect", client_key(user_id=user.id))

    image_bytes = await image.read(settings.max_upload_bytes + 1)
    if len(image_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail="The product image exceeds the configured size limit",
        )
    if sniff_image(image_bytes) is None:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP image")

    barcode = extract_barcode(image_bytes)
    ocr = resolve_ocr_read(image_bytes, settings)

    parsed = parse_ingredient_text(ocr.text, alias_map(db))
    names = parsed.names

    facts = [
        IngredientFactsResponse(
            name=item.name,
            known=item.known,
            reviewed=item.reviewed,
            function=item.function,
            irritancy=item.irritancy,
            comedogenicity=item.comedogenicity,
            pregnancy_flag=item.pregnancy_flag,
            sensitivity_flag=item.sensitivity_flag,
            source=item.source,
            confidence=item.confidence,
            notes=list(item.notes),
        )
        for item in lookup_many(db, names)
    ]

    notes = list(parsed.notes)
    if ocr.error and ocr.status != OCR_UNAVAILABLE:
        notes.append(f"The OCR reader reported a failure: {ocr.error}")

    return InspectResponse(
        barcode=barcode,
        ocr_provider=ocr.provider,
        ocr_status=ocr.status,
        is_mock=ocr.is_mock,
        ocr_error=ocr.error,
        text=ocr.text,
        ingredients=[
            IngredientCandidate(
                raw=item.raw,
                name=item.name,
                matched=item.matched,
                matched_name=item.matched_name,
            )
            for item in parsed.ingredients
        ],
        ingredient_names=list(names),
        unmatched_count=parsed.unmatched_count,
        complete=parsed.complete,
        may_contain=list(parsed.may_contain),
        facts=facts,
        notes=notes,
        status_message=_STATUS_MESSAGES.get(
            ocr.status, "The OCR reader returned an unexpected status."
        ),
        message=CONFIRM_MESSAGE,
    )


__all__ = ["CONFIRM_MESSAGE", "InspectResponse", "IngredientFactsResponse", "inspect_product", "router"]
