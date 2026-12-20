"""The routine rules: where a step goes, in what order, and what may not share a slot.

Pure module. No session, no ORM, no model, no photograph, no clock. It takes the
products the caller owns — each with its M3.7 suitability verdict already
computed — plus the conflict rules the knowledge base holds for those products'
ingredients, and returns a routine.

## The rule this module exists to enforce

**A step appears in the routine only when its position can be justified, and an
unjustifiable product is reported rather than placed.**

The old placeholder in `backend/app/api/routes.py` did the opposite: it mapped
owned products onto roles and returned them, with no conflict checking and no
statement about what it did not know. Because the knowledge base ships empty,
that placeholder told every user their routine was fine while having checked
nothing at all.

## Why the layer order is a constant

Thinnest to thickest is a property of the *role*, not of a product. `LAYER_ORDER`
is therefore a table keyed by role, and nothing about a product other than its
role can move it. A product with an unrecognised role is never placed — an
unrecognised role is not a role with no position, and guessing one would invent a
step.

## Why conflict checking is asymmetric on purpose

A **reviewed** conflict rule blocks the pairing: two products whose ingredients
should not be layered are not placed in the same period, and the second one is
reported with the rule, its source and its confidence. This is the case where
acting on the rule prevents harm.

An **unreviewed** rule is reported and enforces nothing. It appears in
`unreviewed_conflicts` so the user can see that the system has heard of the
pairing and cannot back it up. Enforcing an unsourced rule would forbid a user
from using two products they own on the strength of a rumour with a database row,
and *not reporting* it would hide a known gap.

## Why the block is per-pair, not per-period

A conflict between two products does not make either product unusable; it makes
the *pairing* unusable. The product with the earlier layer position keeps its
slot and the later one is blocked, so a user is never told to throw away a
product because of what it might be layered with — only that this particular
combination is not one the knowledge base supports. Which of the two is blocked
is decided by layer order and then by name, never by a score.

## What is deliberately absent

**No score, no rating, no rank, no percent** — in the result type or in the
serialised form, for the reason M3.8 gives.

**No frequency prescription.** `WEEKLY_ROLES` schedules a role on stated
weekdays because the role is not a daily step; it does not say how often a
*person* should use it. Deciding that is a clinical judgement this package has no
evidence to make, and a per-user frequency field would be exactly the kind of
number that gets tuned without data.

**No clock and no date.** The weekly schedule is weekdays, not dates, so the
output is a pure function of its inputs and the same routine is produced on
every day of the week. A date-stamped schedule would silently change what the
user is told depending on when they asked.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY
from ai.suitability.engine import Reason
from backend.app.scanner.knowledge import UNKNOWN, ConflictRule

__all__ = [
    "RoutineProduct",
    "RoutineProfile",
    "PlacedStep",
    "UnplacedProduct",
    "ConflictFinding",
    "RoutineResult",
    "build_routine",
    "LAYER_ORDER",
    "PERIOD_ROLES",
    "WEEKLY_ROLES",
    "WEEKDAYS",
    "REASON_CODES",
    "CONFLICT_RULE_CODES",
    "VERDICT_BLOCKS_PLACEMENT",
    "MINIMAL_ROUTINE_ROLES",
    "MISSING_SIGNAL_FEEDBACK",
    "MISSING_SIGNAL_SKIN_TYPE",
]


# --- the vocabularies --------------------------------------------------------


# Layer position, lowest number applied first. A property of the role alone.
LAYER_ORDER: dict[str, int] = {
    "CLEANSER": 10,
    "TONER": 20,
    "EXFOLIANT": 30,
    "TREATMENT": 40,
    "SERUM": 50,
    "MOISTURIZER": 60,
    "OIL": 70,
    "SUN_PROTECTION": 80,
    "MASK": 90,
}

# Which roles belong in which period. Sun protection is morning-only: it is a
# daytime step by definition, and placing it in the evening would be a step with
# no purpose. A mask is evening-only because it is a leave-on-then-rinse step,
# not because of anything about the product.
PERIOD_ROLES: dict[str, frozenset[str]] = {
    "MORNING": frozenset({"CLEANSER", "TONER", "SERUM", "MOISTURIZER", "OIL", "SUN_PROTECTION"}),
    "EVENING": frozenset(
        {"CLEANSER", "TONER", "EXFOLIANT", "TREATMENT", "SERUM", "MOISTURIZER", "OIL", "MASK"}
    ),
}

# Roles that are not daily steps. The weekdays are a stated default for the role,
# not a recommendation for the person — see the module docstring.
WEEKLY_ROLES: dict[str, tuple[str, ...]] = {
    "EXFOLIANT": ("MONDAY", "THURSDAY"),
    "MASK": ("SUNDAY",),
}

WEEKDAYS: tuple[str, ...] = (
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
)

# The steps a routine is built around. These are the roles whose absence is worth
# saying out loud, because a routine with no sun protection is a different thing
# from a routine that happens not to include a toner.
MINIMAL_ROUTINE_ROLES: tuple[str, ...] = ("CLEANSER", "MOISTURIZER", "SUN_PROTECTION")

# Conflict rule codes that mean "these two must not be layered". `NO_CONFLICT` is
# the seeded demonstration rule and deliberately means the opposite; any code
# outside this set is reported and enforces nothing, because an unrecognised
# code is not a code that happens to be harmless.
CONFLICT_RULE_CODES: frozenset[str] = frozenset(
    {
        "AVOID_LAYERING",
        "DO_NOT_LAYER",
        "SEPARATE_AM_PM",
        "SAME_PERIOD_CONFLICT",
    }
)

# The only verdicts that may be placed. `INSUFFICIENT_EVIDENCE` is deliberately
# absent: a product the knowledge base cannot assess is not thereby a product
# that belongs in a routine.
VERDICT_BLOCKS_PLACEMENT: frozenset[str] = frozenset({AVOID, INSUFFICIENT_EVIDENCE})


# --- the reason codes --------------------------------------------------------


PRODUCT_NOT_OWNED = "PRODUCT_NOT_OWNED"
NO_ROLE_RECORDED = "NO_ROLE_RECORDED"
UNRECOGNISED_ROLE = "UNRECOGNISED_ROLE"
AVOID_VERDICT = "AVOID_VERDICT"
INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
UNRECOGNISED_VERDICT = "UNRECOGNISED_VERDICT"
ROLE_NOT_IN_PERIOD = "ROLE_NOT_IN_PERIOD"
REVIEWED_CONFLICT = "REVIEWED_CONFLICT"
EXPIRED_PRODUCT = "EXPIRED_PRODUCT"

REASON_CODES: tuple[str, ...] = (
    PRODUCT_NOT_OWNED,
    NO_ROLE_RECORDED,
    UNRECOGNISED_ROLE,
    AVOID_VERDICT,
    INSUFFICIENT_EVIDENCE,
    UNRECOGNISED_VERDICT,
    ROLE_NOT_IN_PERIOD,
    REVIEWED_CONFLICT,
    EXPIRED_PRODUCT,
)

MISSING_SIGNAL_FEEDBACK = "feedback_adaptation"
MISSING_SIGNAL_SKIN_TYPE = "skin_type"


# --- the inputs --------------------------------------------------------------


@dataclass(frozen=True)
class RoutineProduct:
    """One product the caller owns, with its M3.7 verdict already computed.

    The verdict is **passed in**, never re-derived here — the same rule M3.8
    follows. A routine that recomputed verdicts would be a second implementation
    of the suitability rules, and the two would drift.

    `expiry` is a date string or `None`, and it is compared against `as_of`
    because this module takes no clock: a pure function cannot read the date, so
    the caller supplies it and the output stays reproducible.
    """

    product_id: str
    name: str
    routine_role: str | None = None
    verdict: str = INSUFFICIENT_EVIDENCE
    reasons: tuple[Reason, ...] = ()
    ingredient_names: tuple[str, ...] = ()
    expiry: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "routine_role": self.routine_role,
            "verdict": self.verdict,
            "ingredient_names": list(self.ingredient_names),
            "expiry": self.expiry,
        }


@dataclass(frozen=True)
class RoutineProfile:
    """What the engine knows about the person, which today is nothing it acts on.

    This type is deliberately near-empty. `SkinProfile`'s self-reported type,
    sensitivity and concerns are all readable, and none of them may order a step:
    the M3.3 classifier abstains by default, M3.5 refuses skin tone, and a routine
    that reordered itself around a self-reported type would be a claim this
    package has no evidence to make. The response says so in `missing_signals`
    rather than leaving the reader to assume a personalisation happened.

    It exists so the signature says *where* a personalisation would enter if one
    were ever justified, and so a future addition is a visible change to a
    declared type rather than a silent new argument.
    """

    skin_type: str | None = None


# --- the outputs -------------------------------------------------------------


@dataclass(frozen=True)
class PlacedStep:
    """One step in the routine, with everything needed to check why it is there."""

    product_id: str
    product_name: str
    role: str
    period: str
    layer_position: int
    weekdays: tuple[str, ...]
    verdict: str
    explanation: str

    @property
    def is_daily(self) -> bool:
        return not self.weekdays

    def to_dict(self) -> dict[str, object]:
        return {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "role": self.role,
            "period": self.period,
            "layer_position": self.layer_position,
            "weekdays": list(self.weekdays),
            "verdict": self.verdict,
            "explanation": self.explanation,
        }


@dataclass(frozen=True)
class UnplacedProduct:
    """A product that is not in the routine, and the reason it is not.

    Every entry carries a `reason_code` from `REASON_CODES`. A product with no
    code would be an absence the user cannot interrogate, which is the failure
    mode this whole package exists to prevent.
    """

    product_id: str
    product_name: str
    role: str | None
    verdict: str
    reason_code: str
    explanation: str
    conflict: "ConflictFinding | None" = None

    def to_dict(self) -> dict[str, object]:
        return {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "role": self.role,
            "verdict": self.verdict,
            "reason_code": self.reason_code,
            "explanation": self.explanation,
            "conflict": self.conflict.to_dict() if self.conflict else None,
        }


@dataclass(frozen=True)
class ConflictFinding:
    """One pairing the knowledge base has something to say about.

    `reviewed` decides whether it enforces anything, and it travels with the
    finding rather than being resolved by the caller, so a consumer cannot
    accidentally enforce an unsourced rule by forgetting to check.
    """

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

    @property
    def enforces(self) -> bool:
        return self.reviewed and self.enforced

    def to_dict(self) -> dict[str, object]:
        return {
            "ingredient_a": self.ingredient_a,
            "ingredient_b": self.ingredient_b,
            "rule_code": self.rule_code,
            "notes": self.notes,
            "source": self.source,
            "confidence": self.confidence,
            "product_a": self.product_a,
            "product_b": self.product_b,
            "reviewed": self.reviewed,
            "enforced": self.enforced,
        }


@dataclass(frozen=True)
class MissingSignal:
    """A signal this engine cannot use, with the reason read from the system."""

    signal: str
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"signal": self.signal, "reason": self.reason}


@dataclass(frozen=True)
class RoutineResult:
    """The routine, everything that is not in it, and what could not be checked.

    `unreviewed_conflicts` is separate from `enforced_conflicts` because the
    difference is the whole point: one is a sourced statement that stopped a
    pairing, the other is a rumour the system has heard and will not act on.
    """

    morning: tuple[PlacedStep, ...] = ()
    evening: tuple[PlacedStep, ...] = ()
    unplaced_products: tuple[UnplacedProduct, ...] = ()
    enforced_conflicts: tuple[ConflictFinding, ...] = ()
    unreviewed_conflicts: tuple[ConflictFinding, ...] = ()
    missing_roles: tuple[str, ...] = ()
    missing_signals: tuple[MissingSignal, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.morning and not self.evening

    def to_dict(self) -> dict[str, object]:
        return {
            "morning": [step.to_dict() for step in self.morning],
            "evening": [step.to_dict() for step in self.evening],
            "unplaced_products": [item.to_dict() for item in self.unplaced_products],
            "enforced_conflicts": [item.to_dict() for item in self.enforced_conflicts],
            "unreviewed_conflicts": [item.to_dict() for item in self.unreviewed_conflicts],
            "missing_roles": list(self.missing_roles),
            "missing_signals": [item.to_dict() for item in self.missing_signals],
            "notes": list(self.notes),
        }


# --- the rules ---------------------------------------------------------------


def _role_key(role: str | None) -> str:
    return (role or "").strip().upper()


def _expired(product: RoutineProduct, as_of: str | None) -> bool:
    """Whether the product is past its expiry against a caller-supplied date.

    String comparison of ISO dates is exact and needs no clock, which is what
    keeps this module pure. `as_of` of `None` means the caller did not supply a
    date, and an unknown date is not a reason to call a product expired.
    """
    if not product.expiry or not as_of:
        return False
    return product.expiry < as_of


def _placement_refusal(
    product: RoutineProduct, as_of: str | None
) -> tuple[str, str] | None:
    """Why this product may not be placed at all, or `None` if it may be.

    The checks run in a fixed order and the first one that fires is reported, so
    the same product always produces the same reason. Order matters: a product
    with no role is reported as having no role even if its verdict is also
    blocking, because a missing role is the thing the user can fix.
    """
    role = _role_key(product.routine_role)
    if not role:
        return (
            NO_ROLE_RECORDED,
            "This product has no routine role recorded, so there is no position "
            "to place it at. That is not the same as it belonging nowhere.",
        )
    if role not in LAYER_ORDER:
        return (
            UNRECOGNISED_ROLE,
            f"'{product.routine_role}' is not a routine role this engine knows, so "
            "it is not placed rather than guessed at.",
        )
    if _expired(product, as_of):
        return (
            EXPIRED_PRODUCT,
            f"This product's recorded expiry ({product.expiry}) is before {as_of}, "
            "so it is not placed in a routine.",
        )
    if product.verdict == AVOID:
        return (
            AVOID_VERDICT,
            "The suitability engine returned AVOID for this product against your "
            "profile, so it is not placed in a routine.",
        )
    if product.verdict == INSUFFICIENT_EVIDENCE:
        return (
            INSUFFICIENT_EVIDENCE,
            "The knowledge base cannot support a verdict on this product's "
            "ingredients. It is not placed, and that is not a judgement that it "
            "is unsuitable — it is a statement that nothing is known.",
        )
    if product.verdict not in (GOOD, OKAY):
        return (
            UNRECOGNISED_VERDICT,
            f"The suitability engine returned '{product.verdict}', which this "
            "engine does not recognise, so the product is not placed.",
        )
    return None


def _conflict_between(
    product: RoutineProduct, other: RoutineProduct, rules: tuple[ConflictRule, ...]
) -> tuple[ConflictFinding, ...]:
    """Every conflict rule that speaks to this pair of products.

    A rule fires when one of its ingredients is in `product` and the other is in
    `other`. Both sides must be present — a rule about an ingredient neither
    product contains is not a conflict between them, and the same ingredient
    appearing in both products is a duplication the caller should see, not a
    conflict, so it is handled by the overlap note rather than here.
    """
    mine = {name.casefold() for name in product.ingredient_names}
    theirs = {name.casefold() for name in other.ingredient_names}
    if not mine or not theirs:
        return ()

    findings: list[ConflictFinding] = []
    for rule in rules:
        left = rule.ingredient_a.casefold()
        right = rule.ingredient_b.casefold()
        crosses = (left in mine and right in theirs) or (right in mine and left in theirs)
        if not crosses:
            continue
        reviewed = rule.reviewed
        # An unrecognised rule code enforces nothing even when it is reviewed:
        # "reviewed" says the *statement* has a source, not that this engine
        # knows what the statement means.
        enforced = reviewed and rule.rule_code in CONFLICT_RULE_CODES
        findings.append(
            ConflictFinding(
                ingredient_a=rule.ingredient_a,
                ingredient_b=rule.ingredient_b,
                rule_code=rule.rule_code,
                notes=rule.notes,
                source=rule.source,
                confidence=rule.confidence,
                product_a=product.product_id,
                product_b=other.product_id,
                reviewed=reviewed,
                enforced=enforced,
            )
        )
    return tuple(findings)


def _order_key(product: RoutineProduct) -> tuple[int, str, str]:
    """Layer position, then name, then id. Structural, never a quality order.

    The tie-breaks exist so the output is deterministic for two products with the
    same role; they are not a ranking, and there is no numeric signal to rank by.
    """
    return (LAYER_ORDER[_role_key(product.routine_role)], product.name.casefold(), product.product_id)


def _step_for(product: RoutineProduct, period: str) -> PlacedStep:
    role = _role_key(product.routine_role)
    weekdays = WEEKLY_ROLES.get(role, ())
    if weekdays:
        schedule = f"on {', '.join(day.title() for day in weekdays)}"
    else:
        schedule = "every day"
    return PlacedStep(
        product_id=product.product_id,
        product_name=product.name,
        role=role,
        period=period,
        layer_position=LAYER_ORDER[role],
        weekdays=weekdays,
        verdict=product.verdict,
        explanation=(
            f"{product.name} fills the {role.lower().replace('_', ' ')} step, "
            f"applied {schedule} at layer position {LAYER_ORDER[role]}. The "
            "position comes from the role, not from this product."
        ),
    )


# --- the assembly ------------------------------------------------------------


def build_routine(
    products: list[RoutineProduct] | tuple[RoutineProduct, ...],
    profile: RoutineProfile | None = None,
    *,
    conflict_rules: tuple[ConflictRule, ...] = (),
    as_of: str | None = None,
    missing_signals: tuple[MissingSignal, ...] = (),
) -> RoutineResult:
    """Build a routine from what the caller owns.

    The sequence is deliberate:

    1. Refuse placement for anything that cannot be justified (no role,
       unrecognised role, expired, `AVOID`, `INSUFFICIENT_EVIDENCE`).
    2. Find every conflict rule that speaks to a pair of the remaining products.
    3. Place the remaining products in layer order, blocking the *later* product
       of any enforced pair rather than removing either product from the routine.
    4. Report the roles a minimal routine would have that this one does not.

    Nothing is persisted and nothing is scored.
    """
    _ = profile  # read by the service for the missing-signal reason; keys no rule today

    refused: list[UnplacedProduct] = []
    placeable: list[RoutineProduct] = []

    for product in products:
        refusal = _placement_refusal(product, as_of)
        if refusal is None:
            placeable.append(product)
            continue
        code, explanation = refusal
        refused.append(
            UnplacedProduct(
                product_id=product.product_id,
                product_name=product.name,
                role=product.routine_role,
                verdict=product.verdict,
                reason_code=code,
                explanation=explanation,
            )
        )

    # Conflicts are computed over the placeable set, because a product that is
    # not in the routine cannot conflict with one that is.
    ordered = sorted(placeable, key=_order_key)
    enforced: list[ConflictFinding] = []
    unreviewed: list[ConflictFinding] = []
    # Keyed by (product id, period), not by product id alone. A conflict makes a
    # *pairing* unusable, and a pairing only exists in a period where both
    # products appear: a serum and an evening-only exfoliant never meet in the
    # morning, so blocking the serum from the morning too would remove a step
    # that has nothing to do with the rule. This is the same "the pairing is
    # unusable, not the products" rule the docstring states, applied to periods.
    blocked: dict[tuple[str, str], ConflictFinding] = {}

    for index, product in enumerate(ordered):
        for other in ordered[index + 1 :]:
            for finding in _conflict_between(product, other, conflict_rules):
                if not finding.enforces:
                    unreviewed.append(finding)
                    continue
                enforced.append(finding)
                # The later product in layer order is the one held back, so the
                # earlier one keeps its slot. Which of the two is blocked is
                # decided by position and name, never by a score. Only the
                # periods where *both* would appear are affected.
                for period in ("MORNING", "EVENING"):
                    in_product = _role_key(product.routine_role) in PERIOD_ROLES[period]
                    in_other = _role_key(other.routine_role) in PERIOD_ROLES[period]
                    if not (in_product and in_other):
                        continue
                    blocked.setdefault((other.product_id, period), finding)

    morning: list[PlacedStep] = []
    evening: list[PlacedStep] = []
    held_back: list[UnplacedProduct] = []
    period_blocked: list[UnplacedProduct] = []

    for product in ordered:
        role = _role_key(product.routine_role)
        periods = [
            period
            for period in ("MORNING", "EVENING")
            if role in PERIOD_ROLES[period]
        ]
        if not periods:
            period_blocked.append(
                UnplacedProduct(
                    product_id=product.product_id,
                    product_name=product.name,
                    role=product.routine_role,
                    verdict=product.verdict,
                    reason_code=ROLE_NOT_IN_PERIOD,
                    explanation=(
                        f"The {role.lower().replace('_', ' ')} step has no period in "
                        "this engine, so the product is not placed."
                    ),
                )
            )
            continue

        for period in periods:
            blocking = blocked.get((product.product_id, period))
            if blocking is not None:
                held_back.append(
                    UnplacedProduct(
                        product_id=product.product_id,
                        product_name=product.name,
                        role=product.routine_role,
                        verdict=product.verdict,
                        reason_code=REVIEWED_CONFLICT,
                        explanation=(
                            f"A reviewed rule says {blocking.ingredient_a} and "
                            f"{blocking.ingredient_b} should not be layered, and "
                            f"both are in your {period.lower()} routine. The other "
                            "product keeps its step; this one is held back from it."
                        ),
                        conflict=blocking,
                    )
                )
                continue
            bucket = morning if period == "MORNING" else evening
            bucket.append(_step_for(product, period))

    refused.extend(held_back)
    refused.extend(period_blocked)

    # A role counts as present when the product is placed in at least one period.
    # A product held back from both periods does not supply the step, so a routine
    # whose sunscreen was held back says it has no sunscreen.
    placed_roles = {step.role for step in morning + evening}
    missing_roles = tuple(role for role in MINIMAL_ROUTINE_ROLES if role not in placed_roles)

    notes: list[str] = []
    if not ordered:
        notes.append(
            "No product could be placed. Nothing in this routine is a judgement "
            "that your products are unsuitable — the routine is empty because "
            "the knowledge base could not support a placement."
        )
    if unreviewed:
        notes.append(
            f"{len(unreviewed)} conflict pairing(s) have no source or no stated "
            "confidence, so they were reported and not enforced."
        )
    if enforced:
        notes.append(
            f"{len(enforced)} reviewed conflict pairing(s) were enforced. Each "
            "one names its source and confidence."
        )
    if missing_roles:
        notes.append(
            "This routine has no "
            + ", ".join(role.lower().replace("_", " ") for role in missing_roles)
            + " step. That is a gap in what you own, not a recommendation to buy one."
        )

    return RoutineResult(
        morning=tuple(sorted(morning, key=lambda step: (step.layer_position, step.product_name.casefold(), step.product_id))),
        evening=tuple(sorted(evening, key=lambda step: (step.layer_position, step.product_name.casefold(), step.product_id))),
        unplaced_products=tuple(
            sorted(refused, key=lambda item: (item.reason_code, item.product_name.casefold(), item.product_id))
        ),
        enforced_conflicts=tuple(enforced),
        unreviewed_conflicts=tuple(unreviewed),
        missing_roles=missing_roles,
        missing_signals=tuple(missing_signals),
        notes=tuple(notes),
    )
