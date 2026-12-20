"""`POST /api/v1/products/suitability` — is this product a good idea, and why.

Two request shapes, one response, because the same question is asked two ways:
by a product already in the catalog, and by a list of ingredient names the user
typed or confirmed from a label.

## The decisions

**Nothing is persisted.** No row, no audit entry. A suitability verdict is
derived data about a product and a profile, recomputable on demand, and storing
it would create a durable record of "we told this user to avoid this product"
with no retention rule and no deletion path.

**No photograph is read and no model is called.** The profile is self-reported
only, the ingredients come from the catalog or from the caller, and the rules
are deterministic. `INSUFFICIENT_EVIDENCE` is a real answer here, and no amount
of request volume changes it.

**The verdict vocabulary is closed and includes `INSUFFICIENT_EVIDENCE`.**
`extra="forbid"` on the response, so a future caller cannot add a numeric score
next to the verdict — a score would invite a threshold, and a threshold on a
knowledge base that ships empty is a number nobody can justify.

**`skipped_checks` is returned.** A pregnancy check that did not run because
nobody asked is materially different from one that ran and found nothing, and a
response that cannot say which happened lets a reader assume the reassuring one.

**The rate limit is its own bucket.** A suitability question reads the catalog
and runs six rules — a different cost from a scan, a scan upload or an agent
turn, and sharing a bucket would refuse one capability for a reason that has
nothing to do with it.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai.suitability import INSUFFICIENT_EVIDENCE, VERDICTS
from ai.suitability.engine import Reason, SuitabilityVerdict
from ai.suitability.service import assess_ingredients, assess_product, profile_for_user
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key

logger = logging.getLogger("skinsense.suitability")

router = APIRouter(prefix="/api/v1/products", tags=["products"])

SAFETY_NOTICE = (
    "This compares a product's ingredients with what your profile says, using "
    "reviewed ingredient facts. It is not medical advice, it is not a diagnosis, "
    "and it does not replace an evaluation by a qualified professional."
)

NO_EVIDENCE_MESSAGE = (
    "There is not enough reviewed information about these ingredients to say "
    "whether this product suits you. That is not the same as it being suitable."
)


class SuitabilityRequest(BaseModel):
    """Either a product id or a list of ingredient names. Never both, never neither.

    A single `model_validator` rather than two endpoints, because the response
    shape and every rule are identical and two endpoints would be two places for
    the safety notice to drift.
    """

    model_config = ConfigDict(extra="forbid")

    product_id: str | None = Field(default=None, max_length=36)
    ingredients: list[str] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def exactly_one_source(self) -> "SuitabilityRequest":
        has_product = bool(self.product_id and self.product_id.strip())
        has_list = bool(self.ingredients)
        if has_product and has_list:
            raise ValueError("Give either a product_id or a list of ingredients, not both.")
        if not has_product and not has_list:
            raise ValueError("Give either a product_id or a list of ingredients.")
        return self

    def cleaned_ingredients(self) -> list[str]:
        """Non-empty names, trimmed. Blank entries are dropped rather than assessed.

        A blank name would come back as an unknown ingredient and inflate the
        "could not review" count for a reason that is the caller's typo.
        """
        return [name.strip() for name in (self.ingredients or []) if name and name.strip()]


class ReasonResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: str
    ingredient: str
    flag: str
    value: str
    severity: str
    explanation: str
    source: str | None = None
    confidence: str


class SuitabilityResponse(BaseModel):
    """One verdict, its reasons, and what could not be checked.

    There is deliberately no `score` field and no `rating`. A number next to a
    verdict invites a threshold, and a threshold on a knowledge base that ships
    empty is a number nobody can justify.
    """

    model_config = ConfigDict(extra="forbid")

    verdict: str
    reasons: list[ReasonResponse] = Field(default_factory=list)
    unknown_ingredients: list[str] = Field(default_factory=list)
    unreviewed_ingredients: list[str] = Field(default_factory=list)
    skipped_checks: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    message: str
    safety_notice: str


def _message_for(verdict: str) -> str:
    if verdict == INSUFFICIENT_EVIDENCE:
        return NO_EVIDENCE_MESSAGE
    if verdict == "AVOID":
        return (
            "A reviewed fact about these ingredients argues against this product "
            "for your profile. Read the reasons below before deciding."
        )
    if verdict == "OKAY":
        return "Nothing reviewed argues against this product, but there are things to note."
    return "Every ingredient that mattered has reviewed facts and none argued against this product."


def _to_response(result: SuitabilityVerdict) -> SuitabilityResponse:
    return SuitabilityResponse(
        verdict=result.verdict,
        reasons=[
            ReasonResponse(
                rule=reason.rule,
                ingredient=reason.ingredient,
                flag=reason.flag,
                value=reason.value,
                severity=reason.severity,
                explanation=reason.explanation,
                source=reason.source,
                confidence=reason.confidence,
            )
            for reason in result.reasons
        ],
        unknown_ingredients=list(result.unknown_ingredients),
        unreviewed_ingredients=list(result.unreviewed_ingredients),
        skipped_checks=list(result.skipped_checks),
        notes=list(result.notes),
        message=_message_for(result.verdict),
        safety_notice=SAFETY_NOTICE,
    )


@router.post("/suitability", response_model=SuitabilityResponse)
def assess_suitability(payload: SuitabilityRequest, user: CurrentUser, db: DbSession):
    """Weigh a product against the caller's own self-reported profile.

    Authenticated and not role-gated: it reads the caller's own `SkinProfile`
    and either the public catalog or names the caller supplied, so there is no
    privileged capability here for a role to protect. It is not consent-gated
    either — it reads no image and creates no new processing of personal data,
    and gating it on `SCAN_PROCESSING` would be a gate on the wrong thing.
    """
    rate_limit_check("product_suitability", client_key(user_id=user.id))

    profile = profile_for_user(db, user.id)

    if payload.product_id and payload.product_id.strip():
        result = assess_product(db, payload.product_id.strip(), profile)
        if result is None:
            raise HTTPException(status_code=404, detail="That product is not in the catalog.")
        return _to_response(result)

    result = assess_ingredients(db, payload.cleaned_ingredients(), profile)
    return _to_response(result)


__all__ = [
    "NO_EVIDENCE_MESSAGE",
    "SAFETY_NOTICE",
    "ReasonResponse",
    "SuitabilityRequest",
    "SuitabilityResponse",
    "assess_suitability",
    "router",
]
