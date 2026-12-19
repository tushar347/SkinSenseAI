"""`POST /api/v1/skin/type` — one photo, one skin-type answer, nothing stored.

M3.3 asks for a skin-type classifier with calibrated confidence and abstention.
This module is the HTTP surface for it, and it is deliberately thin: the
abstention rule, the `SENSITIVE` refusal and the governance live in
`ai/inference/skin_type.py`, because a rule enforced only here would hold only
when the capability is reached over HTTP.

Four decisions, each with the alternative that looks reasonable and is worse:

* **Nothing is persisted.** No row, no image, no audit entry. A skin-type guess
  is not a screening record, and storing it would create a new category of
  personal data with no deletion path, no export path and no retention policy
  yet — the account-deletion cascade would take it with the user, but nothing
  would let the user see or remove one entry on its own. The cost of not storing
  is that a user cannot look back at a past answer, which is a real cost and is
  the reason this is a decision rather than an omission. M3.10 (progress
  tracking) is where a stored history would belong, and it should be designed
  once, with its retention rule, rather than accumulated here.

* **No audit row.** Nothing changed state. The agent makes the same call for the
  same reason, and for a second one that applies here too: an audit row naming a
  user alongside a skin-type inference is health-adjacent data about an
  identified person, kept for no requirement.

* **The capture gate runs first, and a rejection is a 200.** The same gate M3.1
  built, for the same reason: a blurry or too-small photo cannot support a
  skin-type answer, and the response carries the issue codes so the client can
  show the same translated fix hints the report page uses. A 4xx would make the
  client treat a retake instruction as an error.

* **The response carries `result_source`, not just `mock`.** `mock: false` does
  not mean a model answered — a rejected photo and an unavailable model both
  carry it. This is the same distinction `ScanResponse.result_source` draws, and
  the page branches on it the same way.

`result_source` is passed through from the predictor rather than derived from a
stored status, because nothing is stored: there is no second record for it to
disagree with.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ai.inference.quality import assess_image_quality
from ai.inference.skin_type import SkinTypeCode
from ai.inference.skin_type_service import classify_skin_type
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.routes import consent_granted
from backend.app.api.schemas import ImageQualityResponse
from backend.app.api.uploads import sniff_image
from backend.app.core.config import get_settings

logger = logging.getLogger("skinsense.skin_type")

router = APIRouter(prefix="/api/v1/skin", tags=["skin"])

SAFETY_NOTICE = (
    "This is an automated estimate based on visible image characteristics. "
    "It is not a medical diagnosis and does not replace an evaluation by a "
    "qualified professional."
)

# The questionnaire's vocabulary, for the human-readable label beside a code.
# Read from the map on disk rather than duplicated here, so a label change is one
# edit. The map carries five codes and the response can only carry four; the
# extra one is never looked up because the predictor cannot emit it.
_SKIN_TYPE_LABELS: dict[str, str] = json.loads(
    Path("config/skin_type_map.json").read_text(encoding="utf-8")
)

# The message for a photo the gate refused. It states the one fact the issue
# codes do not carry — nothing was analysed — and leaves the advice to the
# translated hints, exactly as the scan route does, so the two cannot contradict
# each other.
REJECTED_MESSAGE = (
    "This photo was not analysed, so there is no skin-type result to read. "
    "The reasons are listed below."
)


class SkinTypeResponse(BaseModel):
    """One skin-type answer.

    `predicted_class` is a closed set of the four photograph-answerable codes.
    `SENSITIVE` is not in it, and that is structural rather than a convention:
    a response schema that admitted it would let a future model hand a client a
    label the product has decided a photograph cannot support. The predictor
    cannot produce it either — see `ai/inference/skin_type.py`.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR", "QUALITY_REJECTED"
    ]
    result_source: Literal["model", "mock", "none"]
    accepted: bool
    issues: list[str] = Field(default_factory=list)
    quality: ImageQualityResponse | None = None
    predicted_class: SkinTypeCode | None = None
    predicted_class_label: str | None = None
    scores: dict[str, float] = Field(default_factory=dict)
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"
    message: str
    model_version: str
    model_name: str = "Skin type classifier"
    safety_notice: str


@router.post("/type", response_model=SkinTypeResponse)
async def classify_skin_type_endpoint(
    image: UploadFile = File(...),
    user: CurrentUser = None,
    db: DbSession = None,
):
    """Classify one photo's skin type, or say why it could not.

    Authenticated and not role-gated: it reads nothing but the bytes the caller
    uploaded, so there is no privileged capability here for a role to protect.
    `SCAN_PROCESSING` consent is required, because this is processing a photo of
    the caller's skin — the same purpose the scan route gates on, and gating one
    while leaving the other open would make the consent meaningless.
    """
    rate_limit_check("skin_type_classify", client_key(user_id=user.id))
    if not consent_granted(db, user.id, "SCAN_PROCESSING"):
        raise HTTPException(status_code=403, detail="SCAN_PROCESSING consent is required")

    settings = get_settings()
    image_bytes = await image.read(settings.max_upload_bytes + 1)
    if len(image_bytes) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="The uploaded image exceeds the configured size limit")
    if sniff_image(image_bytes) is None:
        raise HTTPException(status_code=400, detail="Upload a JPEG, PNG, or WebP image")

    try:
        quality = assess_image_quality(image_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    quality_response = ImageQualityResponse(
        accepted=quality.accepted,
        issues=quality.issues,
        width=quality.width,
        height=quality.height,
        brightness=quality.brightness,
        sharpness=quality.sharpness,
        clipped_fraction=quality.clipped_fraction,
        flatness=quality.flatness,
        skin_fraction=quality.skin_fraction,
    )

    if not quality.accepted:
        # No predictor runs. Returning a result here — even an abstention — would
        # let a caller read "the model was not sure" for a photo that never
        # reached a model, which is a different fact.
        return SkinTypeResponse(
            status="QUALITY_REJECTED",
            result_source="none",
            accepted=False,
            issues=quality.issues,
            quality=quality_response,
            message=REJECTED_MESSAGE,
            model_version=settings.ai_model_version,
            safety_notice=SAFETY_NOTICE,
        )

    result = classify_skin_type(image_bytes)
    return SkinTypeResponse(
        status=result.status,
        result_source=result.result_source,
        accepted=True,
        issues=[],
        quality=quality_response,
        predicted_class=result.predicted_class,
        predicted_class_label=(
            _SKIN_TYPE_LABELS.get(result.predicted_class) if result.predicted_class else None
        ),
        scores=result.scores,
        confidence_category=result.confidence_category,
        message=result.message,
        model_version=result.model_version,
        model_name=result.model_name,
        safety_notice=SAFETY_NOTICE,
    )


__all__ = [
    "REJECTED_MESSAGE",
    "SAFETY_NOTICE",
    "SkinTypeResponse",
    "classify_skin_type_endpoint",
    "router",
]
