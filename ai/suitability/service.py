"""The HTTP-facing service: a product's ingredients, a profile, one verdict.

This module is the seam between the database and the rules. It exists so that
`ai/suitability/engine.py` stays pure — a function of facts and a profile, with
no session and no ORM — and so that every place that needs a profile reads the
same self-reported fields the same way.

## What "the profile" is, and what it is not

`SuitabilityProfile` is built **only** from `SkinProfile`'s self-reported
columns. No photograph is read, no classifier is called, and no field is
inferred:

| Column | Use |
|---|---|
| `skin_type_self_reported` | passed through; no rule keys on it today |
| `sensitivity_self_reported` | decides whether a caution escalates to avoid |
| `primary_concerns` | decides whether a comedogenicity flag is relevant |
| `notes` | not read |

The M3.3 classifier abstains by default and M3.5 refuses skin tone, so there is
no inference path to feed here. Adding one would put a model's guess about
somebody's skin into a verdict about a product they are holding, and that is the
substitution the rest of this package refuses.

## The pregnancy field

`SkinProfile` has no pregnancy column, so `pregnant` is `NOT_ASKED` for every
user today. That is a deliberate gap rather than an oversight: storing pregnancy
status is a new category of health-adjacent data about an identified person, it
needs a retention rule and a deletion path, and no rule in the engine requires
it to produce a correct verdict for anyone else. The consequence is stated in
the response — `skipped_checks` says the pregnancy check did not run, which is
materially different from it running and finding nothing.

## Why the product's ingredients come from the database, not from a scan

A suitability verdict is about a product, so it reads `ProductIngredient`. A
label photo is a *candidate* source and its output is unconfirmed by
construction — `/scanner/inspect` says so in its own response. Feeding an
unconfirmed OCR list into a verdict would compound a misread name with a claim
about the wrong substance.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.suitability.engine import SuitabilityProfile, SuitabilityVerdict, assess
from backend.app.db.models import Ingredient, Product, ProductIngredient, SkinProfile
from backend.app.scanner.knowledge import lookup_many

__all__ = [
    "profile_for_user",
    "profile_from_skin_profile",
    "product_ingredient_facts",
    "assess_product",
    "assess_ingredients",
    "PRODUCT_NOT_FOUND",
]


PRODUCT_NOT_FOUND = "That product is not in the catalog."


def profile_from_skin_profile(skin_profile: SkinProfile | None) -> SuitabilityProfile:
    """Build an engine profile from the self-reported row, or an empty one.

    A user with no `SkinProfile` gets the all-defaults profile, which means every
    check is reported as skipped. That is the honest answer: we know nothing, so
    the response says which checks had nothing to run on, and the verdict is
    `INSUFFICIENT_EVIDENCE` unless a reviewed fact argued against the product
    regardless of who is asking.
    """
    if skin_profile is None:
        return SuitabilityProfile()

    sensitivity = (skin_profile.sensitivity_self_reported or "UNKNOWN").strip().upper()
    concerns = tuple(
        concern.strip() for concern in (skin_profile.primary_concerns or []) if concern and concern.strip()
    )
    return SuitabilityProfile(
        skin_type=skin_profile.skin_type_self_reported,
        sensitivity=sensitivity,
        concerns=concerns,
        # No column, so no value. See the module docstring.
        pregnant="NOT_ASKED",
    )


def profile_for_user(db: Session, user_id: str) -> SuitabilityProfile:
    skin_profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user_id))
    return profile_from_skin_profile(skin_profile)


def product_ingredient_facts(db: Session, product_id: str) -> tuple[Ingredient, ...]:
    """The ingredient names the catalog records for a product, in label order.

    Ordered by `ProductIngredient.id` because INCI lists are ordered by
    descending concentration and the join table preserves insertion order. A
    set-based read would lose that, and so would a sort by name.
    """
    rows = db.scalars(
        select(Ingredient)
        .join(ProductIngredient, ProductIngredient.ingredient_id == Ingredient.id)
        .where(ProductIngredient.product_id == product_id)
        .order_by(ProductIngredient.id)
    ).all()
    return tuple(rows)


def assess_ingredients(
    db: Session,
    ingredient_names: list[str] | tuple[str, ...],
    profile: SuitabilityProfile,
) -> SuitabilityVerdict:
    """Assess a list of ingredient names against one profile.

    The names go through the same `lookup_many` the scanner uses, so an alias
    resolves identically wherever it was read from, and an unknown name is
    reported as unknown rather than skipped.
    """
    return assess(lookup_many(db, ingredient_names), profile)


def assess_product(
    db: Session,
    product_id: str,
    profile: SuitabilityProfile,
) -> SuitabilityVerdict | None:
    """Assess one catalog product. `None` when the product does not exist.

    A `None` return is safe here and would not be in the knowledge base: the
    caller is asking about a *product id* it already resolved, so a miss is a
    404 and not an invitation to assume the product is fine.
    """
    product = db.get(Product, product_id)
    if product is None:
        return None
    facts = product_ingredient_facts(db, product_id)
    return assess(lookup_many(db, [item.name for item in facts]), profile)
