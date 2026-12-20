"""`GET /api/v1/products/recommendations` — three buckets, and no ranking.

## The decisions

**Nothing is persisted.** A recommendation list is derived from the public
catalog and the caller's own profile, recomputable on demand. Storing it would
create a durable record of what we told a named person to put on their skin,
with no retention rule and no deletion path.

**No photograph is read and no model is called.** Every candidate's verdict
comes from the M3.7 rules over catalog ingredients, and the profile is
self-reported. There is no AI output in this response, so there is nothing here
to demo-flag — a `result_source` or a `mock` field would be a claim about a
computation that does not exist.

**The response carries no score, rating, rank or percent.** `extra="forbid"` on
every model means a future caller cannot add one next to the list. A number
would invite a threshold, and a threshold over a knowledge base that ships empty
is a number nobody can justify.

**`missing_signals` is returned.** A reader who is told a list is ordered by
structure but is not told that rating and availability do not exist will assume
they were used.

**Its own rate-limit bucket.** A recommendation request reads the whole catalog
and runs the suitability rules over every product — a different cost from a
single-product suitability question, and sharing a bucket would refuse one
capability for a reason that has nothing to do with it.

## Why the path is not under `/products`

`GET /api/v1/products/recommendations` is **unreachable**. Starlette matches
routes in registration order, and `GET /api/v1/products/{product_id}` is
registered first, so it matches `recommendations` as a product id and answers
404. `POST /api/v1/products/suitability` never hit this only because the
catch-all is GET-only.

Two fixes were possible. Registering this router *before* the catalogue router
would work, and would leave a dependency on the order of two `include_router`
calls that nothing in the code states — so the next person to reorder them, or
to add a static GET under `/products/`, reintroduces the same silent 404. A path
that cannot be shadowed has no such dependency, so this endpoint lives at
`/api/v1/recommendations`: it is derived from the caller's own profile and
cabinet rather than being a product resource, and the address says so.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ai.recommendation.engine import DEFAULT_LIMIT, MAX_LIMIT
from ai.recommendation.service import recommend_for_user
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key

logger = logging.getLogger("skinsense.recommendation")

router = APIRouter(prefix="/api/v1", tags=["products"])

NOT_MEDICAL_ADVICE = (
    "This compares catalog ingredients with what your profile says, using "
    "reviewed ingredient facts. It is not medical advice, it is not a diagnosis, "
    "and it does not replace an evaluation by a qualified professional."
)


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


class ListedProductResponse(BaseModel):
    """One product as it appears in a bucket, with everything needed to check why."""

    model_config = ConfigDict(extra="forbid")

    product_id: str
    name: str
    brand: str | None = None
    category: str | None = None
    routine_role: str | None = None
    price: float | None = None
    verdict: str
    reason_code: str | None = None
    explanation: str | None = None
    fills_role_gap: bool = False
    similar_to: str | None = None
    shared_ingredients: list[str] = Field(default_factory=list)
    reasons: list[ReasonResponse] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class MissingSignalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal: str
    reason: str


class RecommendationResponse(BaseModel):
    """Three buckets, the true totals, and what could not be computed.

    There is deliberately no `score`, no `rating` and no `rank` field. See the
    module docstring.
    """

    model_config = ConfigDict(extra="forbid")

    recommendations: list[ListedProductResponse] = Field(default_factory=list)
    not_recommended: list[ListedProductResponse] = Field(default_factory=list)
    unassessed_products: list[ListedProductResponse] = Field(default_factory=list)
    totals: dict[str, int]
    budget_ceiling: float | None = None
    budget_state: str
    missing_signals: list[MissingSignalResponse] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    safety_notice: str


def _listed(item) -> ListedProductResponse:
    return ListedProductResponse(
        product_id=item.product_id,
        name=item.name,
        brand=item.brand,
        category=item.category,
        routine_role=item.routine_role,
        price=item.price,
        verdict=item.verdict,
        reason_code=item.reason_code,
        explanation=item.explanation,
        fills_role_gap=item.fills_role_gap,
        similar_to=item.similar_to,
        shared_ingredients=list(item.shared_ingredients),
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
            for reason in item.reasons
        ],
        notes=list(item.notes),
    )


@router.get("/recommendations", response_model=RecommendationResponse)
def recommendations(
    user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
):
    """Sort the public catalog against the caller's own profile and cabinet.

    Authenticated and not role-gated: it reads the caller's own `SkinProfile`
    and `OwnedProduct` rows plus the public catalog, so there is no privileged
    capability here for a role to protect. It is not consent-gated either — it
    reads no image and creates no new processing of personal data, and gating it
    on `SCAN_PROCESSING` would be a gate on the wrong thing.
    """
    rate_limit_check("product_recommendations", client_key(user_id=user.id))

    result = recommend_for_user(db, user.id, limit=limit)
    return RecommendationResponse(
        recommendations=[_listed(item) for item in result.recommendations],
        not_recommended=[_listed(item) for item in result.not_recommended],
        unassessed_products=[_listed(item) for item in result.unassessed_products],
        totals=dict(result.totals),
        budget_ceiling=result.budget_ceiling,
        budget_state=result.budget_state,
        missing_signals=[
            MissingSignalResponse(signal=item.signal, reason=item.reason)
            for item in result.missing_signals
        ],
        notes=list(result.notes),
        safety_notice=NOT_MEDICAL_ADVICE,
    )


__all__ = [
    "NOT_MEDICAL_ADVICE",
    "ListedProductResponse",
    "MissingSignalResponse",
    "ReasonResponse",
    "RecommendationResponse",
    "recommendations",
    "router",
]
