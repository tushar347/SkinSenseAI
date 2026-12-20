"""The recommendation rules: which products may be called a recommendation, and why not.

Pure module. No session, no ORM, no model, no photograph. It takes candidates
whose suitability verdict was **already computed by M3.7** and decides which
bucket each one lands in. It never re-derives a verdict and never softens one —
a `GOOD` from the suitability engine is the only thing that can enter
`recommendations`, and that is the whole gate.

## The buckets

| Bucket | Meaning |
|---|---|
| `recommendations` | The suitability engine returned `GOOD`, the price is recorded and usable, it is within the stated budget, and it survived the diversity cap. |
| `not_recommended` | Something specific and sayable is true about this product. Every entry carries a `reason_code`. |
| `unassessed_products` | The knowledge base could not support a verdict. **Not** a recommendation and not an exclusion — nothing argued against it, we simply do not know. |

`unassessed_products` is where the whole catalog sits today, because the
knowledge base ships empty. That is the correct output. The failure this design
exists to prevent is a list that quietly treats "we could not assess it" as
"assessed and fine", which is the same confusion M3.7 refuses inside a single
verdict and is worse across a list, because a list reads as an endorsement.

## Why the order is not a ranking

The order is `(fills a routine role the caller lacks, name, id)` — structural
and deterministic. It is not a quality order, because no quality signal exists:
there is no rating table, and the response says so. Sorting by price would put
the cheapest product first as though cheapness were the thing being recommended;
sorting by ingredient overlap would rank a product above another on the strength
of ingredients that may have no reviewed facts at all.

## The diversity cap is a shape constraint

At most `MAX_PER_BRAND` products from one brand and `MAX_PER_ROLE` products for
one routine role. A list of five near-identical products is not five
recommendations, and the cap is applied to the *list*, not to any product: an
item held back by it is reported with `DIVERSITY_CAP` and an explanation saying
plainly that being held back is not a judgement about the product.

## What is deliberately absent

**No score, no rating, no rank, no percent.** Not in the result type, not in the
serialised form. A number here would invite a threshold, and a threshold over a
knowledge base that ships empty is a number nobody can justify.

**`SellerProduct` is never read.** Sponsored placement is not a filter and not a
tie-break, because a recommendation list whose order a payment can move is a
recommendation list nobody can trust. This module does not read listings at all,
so the influence is impossible rather than merely absent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY
from ai.suitability.engine import Reason

__all__ = [
    "OwnedProduct",
    "Candidate",
    "RecommendationProfile",
    "MissingSignal",
    "ListedProduct",
    "RecommendationResult",
    "recommend",
    "BUDGET_CEILINGS",
    "MAX_PER_BRAND",
    "MAX_PER_ROLE",
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "MAX_LISTED",
    "REASON_CODES",
]


# --- the limits --------------------------------------------------------------


# Shape constraints on the list, not judgements about any product. See the
# module docstring: a list of five near-identical products is not five
# recommendations.
MAX_PER_BRAND = 2
MAX_PER_ROLE = 2

DEFAULT_LIMIT = 10
MAX_LIMIT = 50

# Every bucket is bounded, so a growing catalog cannot turn one request into an
# unbounded response. The true totals are returned alongside, so a capped list
# is visibly capped rather than silently truncated.
MAX_LISTED = 50


# --- the reason codes --------------------------------------------------------


# Not recommended.
ALREADY_OWNED = "ALREADY_OWNED"
AVOID_VERDICT = "AVOID_VERDICT"
OKAY_VERDICT = "OKAY_VERDICT"
PRICE_NOT_RECORDED = "PRICE_NOT_RECORDED"
PRICE_NOT_USABLE = "PRICE_NOT_USABLE"
OVER_BUDGET = "OVER_BUDGET"
DIVERSITY_CAP = "DIVERSITY_CAP"

# Unassessed.
NO_INGREDIENTS_RECORDED = "NO_INGREDIENTS_RECORDED"
UNREVIEWED_INGREDIENTS = "UNREVIEWED_INGREDIENTS"
UNRECOGNISED_VERDICT = "UNRECOGNISED_VERDICT"

REASON_CODES: tuple[str, ...] = (
    ALREADY_OWNED,
    AVOID_VERDICT,
    OKAY_VERDICT,
    PRICE_NOT_RECORDED,
    PRICE_NOT_USABLE,
    OVER_BUDGET,
    DIVERSITY_CAP,
    NO_INGREDIENTS_RECORDED,
    UNREVIEWED_INGREDIENTS,
    UNRECOGNISED_VERDICT,
)


# --- the budget --------------------------------------------------------------


# `SkinProfile.budget_range` is free text in the schema, so an unrecognised
# value is possible and must not be silently treated as "any". `None` as a
# ceiling means *no ceiling was applied*, and every response that has one says
# which of the three states it is in.
BUDGET_CEILINGS: dict[str, float | None] = {
    "UNDER_1500": 1500.0,
    "1500_TO_4000": 4000.0,
    "ABOVE_4000": None,
    "ANY": None,
}


# --- the inputs --------------------------------------------------------------


@dataclass(frozen=True)
class OwnedProduct:
    """A product the caller already has, as this engine needs to see it.

    The ingredient names are what content similarity is computed from. They are
    **catalog facts** — "these two products share Niacinamide" — and not
    evidence that either suits anybody, which is why overlap is reported rather
    than used to order the list.
    """

    product_id: str
    name: str
    routine_role: str | None = None
    ingredients: tuple[str, ...] = ()

    @property
    def ingredient_keys(self) -> frozenset[str]:
        return frozenset(name.strip().casefold() for name in self.ingredients if name.strip())


@dataclass(frozen=True)
class Candidate:
    """One catalog product, with the suitability verdict M3.7 already produced.

    `verdict` is passed in rather than computed here so there is exactly one
    implementation of the rules. A second copy would be a second thing to keep
    in step with the first, and the two would eventually disagree about a
    product a user is holding.
    """

    product_id: str
    name: str
    brand: str | None = None
    category: str | None = None
    routine_role: str | None = None
    price: float | None = None
    ingredients: tuple[str, ...] = ()
    verdict: str = INSUFFICIENT_EVIDENCE
    reasons: tuple[Reason, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def ingredient_keys(self) -> frozenset[str]:
        return frozenset(name.strip().casefold() for name in self.ingredients if name.strip())


@dataclass(frozen=True)
class RecommendationProfile:
    """What this engine needs to know about a person, all of it stated.

    No photograph is read and nothing is inferred. `budget_range` comes from
    `SkinProfile`; `owned` comes from the caller's own cabinet.
    """

    budget_range: str | None = None
    owned: tuple[OwnedProduct, ...] = ()

    @property
    def owned_ids(self) -> frozenset[str]:
        return frozenset(item.product_id for item in self.owned)

    @property
    def owned_roles(self) -> frozenset[str]:
        return frozenset(
            item.routine_role.strip().casefold()
            for item in self.owned
            if item.routine_role and item.routine_role.strip()
        )

    @property
    def budget_key(self) -> str | None:
        if self.budget_range is None:
            return None
        cleaned = self.budget_range.strip().upper()
        return cleaned or None

    @property
    def budget_recognised(self) -> bool:
        return self.budget_key is not None and self.budget_key in BUDGET_CEILINGS

    @property
    def budget_ceiling(self) -> float | None:
        """The price ceiling, or `None` when no ceiling applies.

        `None` here means "no ceiling was applied", which is true in three
        different situations — the user said `ANY`, the user said `ABOVE_4000`,
        and the user said nothing. The response distinguishes them, because
        "we did not check the price" and "any price is fine with you" are not
        the same claim.
        """
        if not self.budget_recognised:
            return None
        return BUDGET_CEILINGS[self.budget_key]


@dataclass(frozen=True)
class MissingSignal:
    """A signal this engine was asked for and cannot compute, with the reason.

    The reason travels with the signal rather than living in a constant here,
    because the person who measured the absence — the service, which read the
    schema — is the one who can say what is missing, and a constant would go
    stale the day the table is added.
    """

    signal: str
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"signal": self.signal, "reason": self.reason}


# --- the output --------------------------------------------------------------


@dataclass(frozen=True)
class ListedProduct:
    """A product as it appears in one bucket, with everything needed to check why."""

    product_id: str
    name: str
    verdict: str
    brand: str | None = None
    category: str | None = None
    routine_role: str | None = None
    price: float | None = None
    reason_code: str | None = None
    explanation: str | None = None
    fills_role_gap: bool = False
    similar_to: str | None = None
    shared_ingredients: tuple[str, ...] = ()
    reasons: tuple[Reason, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "brand": self.brand,
            "category": self.category,
            "routine_role": self.routine_role,
            "price": self.price,
            "verdict": self.verdict,
            "reason_code": self.reason_code,
            "explanation": self.explanation,
            "fills_role_gap": self.fills_role_gap,
            "similar_to": self.similar_to,
            "shared_ingredients": list(self.shared_ingredients),
            "reasons": [reason.to_dict() for reason in self.reasons],
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class RecommendationResult:
    """Three buckets, the true totals, and what could not be computed.

    `totals` holds the counts *before* capping, so a capped bucket is visibly
    capped. `missing_signals` is not decoration: a reader who is told a list is
    ordered by structure but is not told that rating and availability do not
    exist will assume they were used.
    """

    recommendations: tuple[ListedProduct, ...]
    not_recommended: tuple[ListedProduct, ...]
    unassessed_products: tuple[ListedProduct, ...]
    totals: dict[str, int]
    budget_ceiling: float | None
    budget_state: str
    missing_signals: tuple[MissingSignal, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_empty(self) -> bool:
        return not self.recommendations

    def to_dict(self) -> dict[str, object]:
        return {
            "recommendations": [item.to_dict() for item in self.recommendations],
            "not_recommended": [item.to_dict() for item in self.not_recommended],
            "unassessed_products": [item.to_dict() for item in self.unassessed_products],
            "totals": dict(self.totals),
            "budget_ceiling": self.budget_ceiling,
            "budget_state": self.budget_state,
            "missing_signals": [item.to_dict() for item in self.missing_signals],
            "notes": list(self.notes),
        }


# --- the helpers -------------------------------------------------------------


def _budget_state(profile: RecommendationProfile) -> str:
    """Which of the four budget situations this profile is in.

    A response that cannot distinguish "you told us any price is fine" from
    "you told us nothing, so we checked nothing" lets a reader assume the
    reassuring one.
    """
    if profile.budget_key is None:
        return "NOT_STATED"
    if not profile.budget_recognised:
        return "UNRECOGNISED"
    if profile.budget_ceiling is None:
        return "NO_CEILING"
    return "CEILING_APPLIED"


def _fills_gap(candidate: Candidate, profile: RecommendationProfile) -> bool:
    """Whether this product's routine role is one the caller has nothing for.

    A product with no `routine_role` never fills a gap: an unknown role is not a
    missing role, and treating it as one would put unlabelled products at the
    front of every list.
    """
    role = (candidate.routine_role or "").strip()
    if not role:
        return False
    return role.casefold() not in profile.owned_roles


def _best_match(
    candidate: Candidate, owned: tuple[OwnedProduct, ...]
) -> tuple[str | None, tuple[str, ...]]:
    """The owned product sharing the most ingredient names, and the names shared.

    Reported, never used to order. Overlap between two ingredient lists is a
    statement about the catalog, not a statement that either product suits the
    caller — and the shared ingredients are frequently the ones with no reviewed
    facts at all, which is exactly where a "similarity score" would launder
    silence into a ranking.
    """
    if not candidate.ingredient_keys:
        return None, ()

    best: tuple[int, str, str, tuple[str, ...]] | None = None
    for item in owned:
        shared = candidate.ingredient_keys & item.ingredient_keys
        if not shared:
            continue
        names = tuple(sorted(shared))
        # Deterministic: most overlap first, then name, then id, so the same
        # catalog always names the same product.
        key = (-len(names), item.name.casefold(), item.product_id, names)
        if best is None or key < best:
            best = key

    if best is None:
        return None, ()
    names = best[3]
    for item in owned:
        if item.name.casefold() == best[1] and item.product_id == best[2]:
            return item.name, names
    return None, names  # pragma: no cover — the key was built from `owned`


def _entry(
    candidate: Candidate,
    profile: RecommendationProfile,
    *,
    reason_code: str | None = None,
    explanation: str | None = None,
) -> ListedProduct:
    similar_to, shared = _best_match(candidate, profile.owned)
    return ListedProduct(
        product_id=candidate.product_id,
        name=candidate.name,
        brand=candidate.brand,
        category=candidate.category,
        routine_role=candidate.routine_role,
        price=candidate.price,
        verdict=candidate.verdict,
        reason_code=reason_code,
        explanation=explanation,
        fills_role_gap=_fills_gap(candidate, profile),
        similar_to=similar_to,
        shared_ingredients=shared,
        reasons=candidate.reasons,
        notes=candidate.notes,
    )


def _price_usable(price: float | None) -> bool:
    """A price the engine can compare against a ceiling.

    A non-positive price is a catalog defect, not a free product. Recommending
    on it would put a broken row at the front of a budget-constrained list.
    """
    return price is not None and price > 0


def _cap(items: list[ListedProduct]) -> tuple[ListedProduct, ...]:
    return tuple(items[:MAX_LISTED])


# --- the engine --------------------------------------------------------------


def recommend(
    candidates: list[Candidate] | tuple[Candidate, ...],
    profile: RecommendationProfile,
    *,
    missing_signals: tuple[MissingSignal, ...] = (),
    limit: int = DEFAULT_LIMIT,
) -> RecommendationResult:
    """Sort a catalog into three buckets and say why each product landed in one.

    `limit` is clamped into `[1, MAX_LIMIT]` rather than rejected: a caller
    asking for more than the cap is asking for something this module will not
    do, and refusing the whole request over a number would be a worse answer
    than returning the maximum.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    ceiling = profile.budget_ceiling
    budget_state = _budget_state(profile)

    recommendable: list[Candidate] = []
    not_recommended: list[ListedProduct] = []
    unassessed: list[ListedProduct] = []

    for candidate in candidates:
        if candidate.product_id in profile.owned_ids:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=ALREADY_OWNED,
                    explanation="You already have this product in your cabinet.",
                )
            )
            continue

        if not candidate.ingredients:
            unassessed.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=NO_INGREDIENTS_RECORDED,
                    explanation=(
                        "The catalog records no ingredients for this product, so "
                        "there is nothing to assess. That is not the same as the "
                        "product having no ingredients."
                    ),
                )
            )
            continue

        if candidate.verdict == INSUFFICIENT_EVIDENCE:
            unassessed.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=UNREVIEWED_INGREDIENTS,
                    explanation=(
                        "There is not enough reviewed information about this "
                        "product's ingredients to say whether it suits you. That "
                        "is not the same as it being suitable."
                    ),
                )
            )
            continue

        if candidate.verdict == AVOID:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=AVOID_VERDICT,
                    explanation=(
                        "A reviewed fact about this product's ingredients argues "
                        "against it for your profile. The reasons are listed with "
                        "this product."
                    ),
                )
            )
            continue

        if candidate.verdict == OKAY:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=OKAY_VERDICT,
                    explanation=(
                        "Nothing reviewed argues against this product, but "
                        "something about it warrants attention. It is listed here "
                        "rather than recommended so you can read the reasons "
                        "before deciding."
                    ),
                )
            )
            continue

        if candidate.verdict != GOOD:
            # A verdict this module does not know. Refusing to guess is the
            # point: a future verdict must be a reviewed decision here, not a
            # silent fall-through into the recommendation bucket.
            unassessed.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=UNRECOGNISED_VERDICT,
                    explanation=(
                        "This product's verdict is not one this module knows how "
                        "to act on, so it is not recommended."
                    ),
                )
            )
            continue

        if candidate.price is None:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=PRICE_NOT_RECORDED,
                    explanation=(
                        "No price is recorded for this product, so it could not be "
                        "checked against your budget."
                    ),
                )
            )
            continue

        if not _price_usable(candidate.price):
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=PRICE_NOT_USABLE,
                    explanation=(
                        "The recorded price for this product is not a usable "
                        "amount, so it could not be checked against your budget."
                    ),
                )
            )
            continue

        if ceiling is not None and candidate.price > ceiling:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=OVER_BUDGET,
                    explanation=(
                        f"Its recorded price is above the ceiling your profile "
                        f"states ({ceiling:g})."
                    ),
                )
            )
            continue

        recommendable.append(candidate)

    # Structural order. See the module docstring: this is not a quality ranking,
    # because no quality signal exists in this system.
    recommendable.sort(
        key=lambda item: (
            not _fills_gap(item, profile),
            item.name.casefold(),
            item.product_id,
        )
    )

    brand_counts: dict[str, int] = {}
    role_counts: dict[str, int] = {}
    recommended: list[ListedProduct] = []
    over_limit = 0

    for candidate in recommendable:
        brand_key = (candidate.brand or "").strip().casefold()
        role_key = (candidate.routine_role or "").strip().casefold()

        if brand_key and brand_counts.get(brand_key, 0) >= MAX_PER_BRAND:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=DIVERSITY_CAP,
                    explanation=(
                        "Held back so this list is not several products from the "
                        "same brand. This is a limit on the list, not a judgement "
                        "about the product."
                    ),
                )
            )
            continue

        if role_key and role_counts.get(role_key, 0) >= MAX_PER_ROLE:
            not_recommended.append(
                _entry(
                    candidate,
                    profile,
                    reason_code=DIVERSITY_CAP,
                    explanation=(
                        "Held back so this list is not several products for the "
                        "same routine role. This is a limit on the list, not a "
                        "judgement about the product."
                    ),
                )
            )
            continue

        if len(recommended) >= limit:
            # Eligible, but over the caller's limit. Counted and not listed, so
            # the response never implies the list is the whole catalog.
            over_limit += 1
            continue

        if brand_key:
            brand_counts[brand_key] = brand_counts.get(brand_key, 0) + 1
        if role_key:
            role_counts[role_key] = role_counts.get(role_key, 0) + 1
        recommended.append(_entry(candidate, profile))

    totals = {
        "recommendations": len(recommended),
        "not_recommended": len(not_recommended),
        "unassessed_products": len(unassessed),
        "over_limit": over_limit,
    }

    notes: list[str] = [
        "This list is ordered by whether a product fills a routine role you do "
        "not have, then by name. It is not ranked by quality: this system has no "
        "rating to rank by."
    ]

    if budget_state == "NOT_STATED":
        notes.append(
            "Your profile states no budget, so no price ceiling was applied. That "
            "is not the same as every price being fine with you — it means the "
            "price was not checked."
        )
    elif budget_state == "UNRECOGNISED":
        notes.append(
            "Your profile's budget value was not recognised, so no price ceiling "
            "was applied. The price was not checked."
        )
    elif budget_state == "NO_CEILING":
        notes.append("Your profile states no upper price limit, so no ceiling was applied.")

    if not recommended:
        if unassessed:
            notes.append(
                f"No product could be recommended. {len(unassessed)} product(s) "
                "could not be assessed because the ingredient knowledge base has "
                "no reviewed facts for them, and an unassessed product is not a "
                "recommendation."
            )
        else:
            notes.append("No product in the catalog met the conditions for a recommendation.")

    for signal in missing_signals:
        notes.append(f"{signal.signal} was not used: {signal.reason}")

    return RecommendationResult(
        recommendations=tuple(recommended),
        not_recommended=_cap(not_recommended),
        unassessed_products=_cap(unassessed),
        totals=totals,
        budget_ceiling=ceiling,
        budget_state=budget_state,
        missing_signals=tuple(missing_signals),
        notes=tuple(notes),
    )
