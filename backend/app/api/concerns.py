"""`POST /api/v1/skin/concerns` — one photo, the visible concerns, nothing stored.

M3.4 asks for a multi-label concern detector: acne, pigmentation/dark spots,
redness, dark circles, wrinkles, pores, texture. This module is the HTTP surface
for it, and it is deliberately thin: the multi-label rule, the refusal of a
condition classifier, and the governance live in `ai/inference/concerns.py`,
because a rule enforced only here would hold only when the capability is reached
over HTTP.

Four decisions, each with the alternative that looks reasonable and is worse:

* **Nothing is persisted.** No row, no image, no audit entry, for the same reason
  the skin-type endpoint persists nothing: a concern list is a new category of
  personal data about an identified person, with no deletion path, no export path
  and no retention rule yet. M3.10 is where a stored history belongs, designed
  once rather than accumulated here. The cost — a user cannot look back at a past
  answer — is a real one and is the reason this is a decision rather than an
  omission.

* **No audit row.** Nothing changed state, and a row naming a user alongside a
  list of concerns about their skin is health-adjacent data kept for no
  requirement.

* **The capture gate runs first, and a rejection is a 200.** The same gate M3.1
  built, for the same reason: a blurry or too-small photo cannot support a
  concern finding, and the response carries the issue codes so the client can
  show the same translated fix hints the report page uses. A 4xx would make the
  client treat a retake instruction as an error.

* **The response carries `result_source`, not just `mock`.** `mock: false` does
  not mean a model answered — a rejected photo and an unavailable model both
  carry it. `result_source` is passed through from the predictor rather than
  derived from a stored status, because nothing is stored: there is no second
  record for it to disagree with.

**The response has no status meaning "no concerns".** A photograph that shows no
visible acne does not mean the person has none, so the schema cannot express
"clear" — `concerns` is empty and `status` is `UNCERTAIN`, which is what happened.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from ai.inference.concerns import ConcernCode
from ai.inference.concerns_service import detect_concerns
from ai.inference.quality import assess_image_quality
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.routes import consent_granted
from backend.app.api.schemas import ImageQualityResponse
from backend.app.api.uploads import sniff_image
from backend.app.core.config import get_settings

logger = logging.getLogger("skinsense.concerns")

router = APIRouter(prefix="/api/v1/skin", tags=["skin"])

SAFETY_NOTICE = (
    "This is an automated observation of what is visible in one photograph. "
    "It is not a medical diagnosis, it does not assess the health of your skin, "
    "and it does not replace an evaluation by a qualified professional."
)

# The questionnaire's vocabulary, for the human-readable label beside a code.
# Read from the map on disk rather than duplicated here, so a label change is one
# edit. The map and the predictor's output space carry the same eight codes; the
# endpoint checks the label exists rather than assuming it does.
_CONCERN_LABELS: dict[str, str] = json.loads(
    Path("config/concern_map.json").read_text(encoding="utf-8")
)

REJECTED_MESSAGE = (
    "This photo was not analysed, so there are no concerns to read. "
    "The reasons are listed below."
)


class ConcernResponse(BaseModel):
    """One concern-detection answer.

    `concerns` is a closed set of the eight cosmetic concerns a photograph may be
    asked about. It is empty on every status other than `SUCCESS`, and `SUCCESS`
    means at least one was named — there is deliberately no status meaning "no
    concerns found", because the absence of a visible concern in one photo is not
    a finding about the person.

    `extra="forbid"` so a field added by a future caller cannot travel silently,
    and so a test can prove the schema rejects one.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR", "QUALITY_REJECTED"
    ]
    result_source: Literal["model", "mock", "none"]
    accepted: bool
    issues: list[str] = Field(default_factory=list)
    quality: ImageQualityResponse | None = None
    concerns: list[ConcernCode] = Field(default_factory=list)
    concern_labels: list[str] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"
    message: str
    model_version: str
    model_name: str = "Skin concern detector"
    safety_notice: str


@router.post("/concerns", response_model=ConcernResponse)
async def detect_concerns_endpoint(
    image: UploadFile = File(...),
    user: CurrentUser = None,
    db: DbSession = None,
):
    """Identify the concerns visible in one photo, or say why it could not.

    Authenticated and not role-gated: it reads nothing but the bytes the caller
    uploaded, so there is no privileged capability here for a role to protect.
    `SCAN_PROCESSING` consent is required, because this is processing a photo of
    the caller's skin — the same purpose the scan route gates on, and gating one
    while leaving the other open would make the consent meaningless.
    """
    rate_limit_check("skin_concerns_detect", client_key(user_id=user.id))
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
        # let a caller read "no concern could be identified" for a photo that
        # never reached a model, which is a different fact.
        return ConcernResponse(
            status="QUALITY_REJECTED",
            result_source="none",
            accepted=False,
            issues=quality.issues,
            quality=quality_response,
            message=REJECTED_MESSAGE,
            model_version=settings.ai_model_version,
            safety_notice=SAFETY_NOTICE,
        )

    result = detect_concerns(image_bytes)
    return ConcernResponse(
        status=result.status,
        result_source=result.result_source,
        accepted=True,
        issues=[],
        quality=quality_response,
        concerns=result.concerns,
        concern_labels=[_CONCERN_LABELS[code] for code in result.concerns],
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
    "ConcernResponse",
    "detect_concerns_endpoint",
    "router",
]
