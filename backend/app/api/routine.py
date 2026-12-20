"""The routine endpoint: what to put on, in what order, and what was not placed.

This replaces the placeholder that used to live at `GET /api/v1/routine` in
`backend/app/api/routes.py`. The placeholder mapped owned products onto roles and
returned them with a fixed explanation and no conflict checking, which meant it
told every user their routine was fine while having checked nothing — and because
the knowledge base ships empty, "checked nothing" was the *normal* case rather
than an edge case.

## What the response now says

| Field | Meaning |
|---|---|
| `morning` / `evening` | The placed steps, in layer order. A step appears only when its position can be justified. |
| `unplaced_products` | Every owned product that is not in the routine, each with a `reason_code`. |
| `enforced_conflicts` | Reviewed pairings that stopped a step, each with its source and confidence. |
| `unreviewed_conflicts` | Pairings the knowledge base has heard of and cannot back up. **Reported, not enforced.** |
| `missing_roles` | Steps a minimal routine would have that this one does not. |
| `missing_signals` | What this engine could not use, with a reason read from the system at request time. |

## Why `unplaced_products` is not a failure list

`INSUFFICIENT_EVIDENCE` is the verdict for most products today, because the
knowledge base ships empty. A product sitting there is not a product that has
been judged unsuitable; it is a product nothing is known about. The distinction
is the same one M3.7 makes inside a verdict and M3.8 makes across a list, and a
routine is the place where getting it wrong would be most concrete — a user
would simply not be shown a product they own and could reasonably assume the
system had ruled it out.

## Why nothing is persisted

A routine is derived from what the user owns, the knowledge base and their own
profile. Storing it would create a durable record of what we told a named person
to put on their skin, and would go stale the moment a knowledge-base fact was
corrected. Every request recomputes it.

## Not medical advice

The response carries the same notice the suitability and recommendation endpoints
carry. A routine built from reviewed ingredient facts is not a treatment plan,
and a conflict rule is not a diagnosis.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from ai.routine.engine import RoutineResult
from ai.routine.service import routine_for_user
from backend.app.api.deps import CurrentUser, DbSession

router = APIRouter(prefix="/api/v1", tags=["routine"])

NOT_MEDICAL_ADVICE = (
    "This routine is built from reviewed ingredient facts and the products you "
    "own. It is not medical advice and it is not a treatment plan. Ask a "
    "clinician about your own skin."
)


class ReasonResponse(BaseModel):
    """One suitability reason carried through so the caller can see the evidence."""

    model_config = ConfigDict(extra="forbid")

    rule: str
    ingredient: str
    flag: str
    value: str
    severity: str
    explanation: str
    source: str | None = None
    confidence: str


class ConflictResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingredient_a: str
    ingredient_b: str
    rule_code: str
    notes: str | None
    source: str | None
    confidence: str
    product_a: str
    product_b: str
    reviewed: bool
    enforced: bool


class StepResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    product_name: str
    role: str
    period: str
    layer_position: int
    weekdays: list[str]
    verdict: str
    explanation: str


class UnplacedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    product_name: str
    role: str | None
    verdict: str
    reason_code: str
    explanation: str
    conflict: ConflictResponse | None = None


class MissingSignalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal: str
    reason: str


class RoutineResponse(BaseModel):
    """The routine, and everything needed to see what it could not do.

    `extra="forbid"` on every model in this file is what stops a future caller
    from adding a field — a score, a rating, a `frequency` — that the engine
    never produced.
    """

    model_config = ConfigDict(extra="forbid")

    morning: list[StepResponse]
    evening: list[StepResponse]
    unplaced_products: list[UnplacedResponse]
    enforced_conflicts: list[ConflictResponse]
    unreviewed_conflicts: list[ConflictResponse]
    missing_roles: list[str]
    missing_signals: list[MissingSignalResponse]
    notes: list[str]
    not_medical_advice: str


def _conflict(finding) -> ConflictResponse:
    return ConflictResponse(
        ingredient_a=finding.ingredient_a,
        ingredient_b=finding.ingredient_b,
        rule_code=finding.rule_code,
        notes=finding.notes,
        source=finding.source,
        confidence=finding.confidence,
        product_a=finding.product_a,
        product_b=finding.product_b,
        reviewed=finding.reviewed,
        enforced=finding.enforced,
    )


def _step(step) -> StepResponse:
    return StepResponse(
        product_id=step.product_id,
        product_name=step.product_name,
        role=step.role,
        period=step.period,
        layer_position=step.layer_position,
        weekdays=list(step.weekdays),
        verdict=step.verdict,
        explanation=step.explanation,
    )


def _unplaced(item) -> UnplacedResponse:
    return UnplacedResponse(
        product_id=item.product_id,
        product_name=item.product_name,
        role=item.role,
        verdict=item.verdict,
        reason_code=item.reason_code,
        explanation=item.explanation,
        conflict=_conflict(item.conflict) if item.conflict else None,
    )


def to_response(result: RoutineResult) -> RoutineResponse:
    return RoutineResponse(
        morning=[_step(step) for step in result.morning],
        evening=[_step(step) for step in result.evening],
        unplaced_products=[_unplaced(item) for item in result.unplaced_products],
        enforced_conflicts=[_conflict(item) for item in result.enforced_conflicts],
        unreviewed_conflicts=[_conflict(item) for item in result.unreviewed_conflicts],
        missing_roles=list(result.missing_roles),
        missing_signals=[
            MissingSignalResponse(signal=item.signal, reason=item.reason)
            for item in result.missing_signals
        ],
        notes=list(result.notes),
        not_medical_advice=NOT_MEDICAL_ADVICE,
    )


@router.get("/routine", response_model=RoutineResponse)
def read_routine(
    user: CurrentUser,
    db: DbSession,
    as_of: date | None = Query(
        default=None,
        description=(
            "An ISO date (YYYY-MM-DD) to compare recorded expiry dates against. "
            "The engine reads no clock, so without this an expiry is not checked."
        ),
    ),
) -> RoutineResponse:
    """Build the caller's routine from what they own and what the knowledge base says.

    `as_of` is a caller-supplied date rather than a server clock so the engine
    stays a pure function: the same request on a different day produces the same
    routine, and a test can assert an expiry rule without freezing time.

    The parameter is typed `date`, not `str`, so a malformed value is a 422. A
    string would be accepted and then silently compared as text — which for
    `"not-a-date"` means every recorded expiry sorts before it and every product
    looks expired, and for `"2026-1-5"` means a lexicographic comparison against
    `"2026-12-20"` that gets the answer wrong.
    """
    return to_response(routine_for_user(db, user.id, as_of=as_of.isoformat() if as_of else None))
