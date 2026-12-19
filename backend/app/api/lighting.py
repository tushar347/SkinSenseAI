"""`POST /api/v1/skin/lighting` — one photo, how evenly it is lit, nothing stored.

M3.5 asks for a "Skin tone + lighting estimator ... for fairness evaluation,
shade-aware recommendations and lighting correction. Never presented as a
judgement of the user." This module is the HTTP surface for the half of that
which the measurements support: **lighting**. The skin-tone half is refused, and
`ai/inference/lighting.py` records the four measurements that force the refusal.

Five decisions, each with the alternative that looks reasonable and is worse:

* **Nothing is persisted.** No row, no image, no audit entry, for the same reason
  the skin-type and concern endpoints persist nothing: a lighting band is a new
  category of data about an identified person's photograph, with no deletion
  path, no export path and no retention rule yet. M3.10 is where a stored history
  belongs, designed once with its retention rule. The cost — a user cannot look
  back at a past answer — is real, and is why this is a decision rather than an
  omission.

* **No audit row.** Nothing changed state. A row naming a user alongside an
  inference about their photograph is data kept for no requirement.

* **The capture gate runs first, and a rejection is a 200.** The same gate M3.1
  built, for the same reason. A rejected photo reaches no estimator at all, and
  returning a band here would let a caller read a lighting result for a photo
  that was never measured.

* **The response carries no skin-tone field.** Not an empty one, not a `null`
  one — no such field exists in the schema. `extra="forbid"` means a future
  caller cannot add one silently, and a test proves the schema rejects it. This
  is the rule whose violation would be a claim about somebody's skin rather than
  a bug, so it is structural here as well as in the estimator.

* **The band is a property of the photograph, and the messages say so.** The
  `UNEVEN` band covers two thirds of the real dataset, because a close-up of skin
  under one lamp is rarely evenly lit. A message that told the reader their photo
  was "poorly lit" would turn a population quantile into a criticism of their
  photography, so every message says what the band describes and what it does
  not.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from ai.inference.lighting import LightingBand
from ai.inference.lighting_service import measure_lighting
from ai.inference.quality import assess_image_quality
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.routes import consent_granted
from backend.app.api.schemas import ImageQualityResponse
from backend.app.api.uploads import sniff_image
from backend.app.core.config import get_settings

logger = logging.getLogger("skinsense.lighting")

router = APIRouter(prefix="/api/v1/skin", tags=["skin"])

SAFETY_NOTICE = (
    "This describes how evenly one photograph is lit. It is not a medical "
    "diagnosis, it says nothing about your skin, and it does not replace an "
    "evaluation by a qualified professional."
)

REJECTED_MESSAGE = (
    "This photo was not measured, so there is no lighting result to read. "
    "The reasons are listed below."
)


class LightingResponse(BaseModel):
    """One lighting measurement.

    `band` is a closed set of three values describing the photograph. There is
    deliberately no field for skin tone, no field for complexion, and no field
    that could be read as one — the estimator cannot produce one, and a schema
    that admitted it would let a future change hand a client a claim about
    somebody's skin.

    `extra="forbid"` so a field added by a future caller cannot travel silently,
    and so a test can prove the schema rejects one.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["MEASURED", "NOT_MEASURED", "QUALITY_REJECTED"]
    accepted: bool
    issues: list[str] = Field(default_factory=list)
    quality: ImageQualityResponse | None = None
    measured: bool
    band: LightingBand | None = None
    unevenness: float | None = None
    tonal_spread: float | None = None
    message: str
    safety_notice: str


@router.post("/lighting", response_model=LightingResponse)
async def estimate_lighting_endpoint(
    image: UploadFile = File(...),
    user: CurrentUser = None,
    db: DbSession = None,
):
    """Measure how evenly one photo is lit, or say why it could not be.

    Authenticated and not role-gated: it reads nothing but the bytes the caller
    uploaded, so there is no privileged capability here for a role to protect.
    `SCAN_PROCESSING` consent is required, because this is processing a photo of
    the caller's skin — the same purpose the scan route gates on, and gating one
    while leaving the other open would make the consent meaningless.

    There is no `result_source` here, unlike the three model-backed photo
    endpoints. `result_source` distinguishes a measurement from a development
    mock and from an unavailable model; none of those three states exists for a
    capability that computes a statistic and has no mock. Adding the field would
    mean inventing a `model` value for something that is not a model.
    """
    rate_limit_check("skin_lighting_estimate", client_key(user_id=user.id))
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
        # No estimator runs. Returning a band here — even `EVEN` — would let a
        # caller read a lighting result for a photo that was never measured.
        return LightingResponse(
            status="QUALITY_REJECTED",
            accepted=False,
            issues=quality.issues,
            quality=quality_response,
            measured=False,
            message=REJECTED_MESSAGE,
            safety_notice=SAFETY_NOTICE,
        )

    result = measure_lighting(image_bytes)
    return LightingResponse(
        status="MEASURED" if result.measured else "NOT_MEASURED",
        accepted=True,
        issues=[],
        quality=quality_response,
        measured=result.measured,
        band=result.band,
        unevenness=result.unevenness,
        tonal_spread=result.tonal_spread,
        message=result.message,
        safety_notice=SAFETY_NOTICE,
    )


__all__ = [
    "REJECTED_MESSAGE",
    "SAFETY_NOTICE",
    "LightingResponse",
    "estimate_lighting_endpoint",
    "router",
]
