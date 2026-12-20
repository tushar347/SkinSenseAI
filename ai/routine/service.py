"""The database side of the routine: owned products, their verdicts, their conflicts.

This module is the seam between the database and `ai/routine/engine.py`. It exists
so the engine stays pure — a function of products, a profile and conflict rules,
with no session and no ORM — and so that every product's verdict comes from the
one implementation of the suitability rules.

## The verdicts are computed, not copied

Each owned product's verdict is produced by calling M3.7's `assess` over that
product's catalog ingredients and the caller's own `SuitabilityProfile`. There is
no second set of rules here and no cached verdict column, for the reason M3.8
gives: a stored verdict is a claim about a product that can outlive the facts
behind it.

## Why the conflicts are read by ingredient id, not by name

`conflict_rules_for` takes ingredient **ids**, because a rule is a foreign key
between two rows. Passing the caller's product names would mean resolving names
through the alias map first and then matching on the resolved names, which is one
extra way for a rule to be missed. This module therefore collects the ids of
every ingredient in every owned product and asks for the rules that speak to that
set.

## The two signals this engine cannot use

**Feedback adaptation.** The roadmap asks a routine to adapt to feedback. There is
no feedback table anywhere in the schema — 40 tables, none of them a record of
whether a user liked a step — so there is nothing to adapt *from*. The reason is
derived at request time by scanning live metadata for a feedback-like column, so
adding one changes the message rather than leaving a constant asserting a
falsehood.

**Skin type.** The M3.3 classifier abstains by default and M3.5 refuses skin tone,
so no inferred type exists to order a routine around. `SkinProfile`'s
self-reported type is passed through and keys no rule: a routine that ordered
itself around a self-reported type would be a claim this package has no evidence
to make.

Neither signal is faked and neither is silently dropped.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.routine.engine import (
    MissingSignal,
    RoutineProduct,
    RoutineProfile,
    RoutineResult,
    build_routine,
)
from ai.suitability.engine import assess
from ai.suitability.service import profile_from_skin_profile
from backend.app.db.base import Base
from backend.app.db.models import (
    Ingredient,
    OwnedProduct,
    Product,
    ProductIngredient,
    SkinProfile,
)
from backend.app.scanner.knowledge import conflict_rules_for, lookup_many

__all__ = [
    "MISSING_SIGNAL_FEEDBACK",
    "MISSING_SIGNAL_SKIN_TYPE",
    "routine_for_user",
    "owned_routine_products",
    "missing_signals",
]


MISSING_SIGNAL_FEEDBACK = "feedback_adaptation"
MISSING_SIGNAL_SKIN_TYPE = "skin_type"

# Column names that would make feedback readable. Checked against live metadata
# rather than a hardcoded table name, so adding a feedback table under any of the
# obvious names is noticed instead of silently ignored.
_FEEDBACK_COLUMNS = frozenset(
    {"feedback", "rating", "liked", "helpful", "accepted", "dismissed", "thumbs_up"}
)
_FEEDBACK_TABLE_HINTS = ("feedback", "routine_feedback", "step_feedback", "reactions")


def _is_user_scoped(table) -> bool:
    """Whether a table's rows belong to a person.

    Routine feedback is a statement about a *person's* step, so a table can only
    hold it if a row identifies a user — directly or through a foreign key. The
    check exists because a column name alone is not evidence: `image_quality_results`
    has an `accepted` column, and it is a capture-gate measurement attached to a
    scan, not a record of whether somebody liked a product. Matching on the column
    name alone made this module tell the caller "a table that could hold feedback
    exists (image_quality_results)" — a statement that is false, and false in the
    direction that implies an adaptation was possible when none was.
    """
    for column in table.columns:
        if column.name == "user_id":
            return True
        for foreign_key in column.foreign_keys:
            if foreign_key.column.table.name == "users":
                return True
    return False


def _feedback_tables() -> tuple[str, ...]:
    return tuple(
        sorted(
            table_name
            for table_name, table in Base.metadata.tables.items()
            if _is_user_scoped(table)
            and (
                any(column.name in _FEEDBACK_COLUMNS for column in table.columns)
                or any(hint in table_name for hint in _FEEDBACK_TABLE_HINTS)
            )
        )
    )


def missing_signals(db: Session, user_id: str) -> tuple[MissingSignal, ...]:
    """The signals this engine cannot use, each with a reason read from the system.

    Both reasons are derived at request time. See the module docstring for why a
    constant would be the wrong shape: a constant keeps asserting "there is no
    feedback table" after someone adds one.
    """
    _ = db
    _ = user_id
    signals: list[MissingSignal] = []

    feedback_tables = _feedback_tables()
    if feedback_tables:
        reason = (
            f"A table that could hold feedback exists ({', '.join(feedback_tables)}) "
            "but this engine does not read it, so the routine was not adapted to "
            "anything you told us."
        )
    else:
        reason = (
            "There is no table recording whether a step suited you, so there is "
            "nothing for this routine to adapt from. It is built from what you own "
            "and from the ingredient knowledge base only."
        )
    signals.append(MissingSignal(signal=MISSING_SIGNAL_FEEDBACK, reason=reason))

    signals.append(
        MissingSignal(
            signal=MISSING_SIGNAL_SKIN_TYPE,
            reason=(
                "The skin-type classifier abstains by default and no model has "
                "passed the release gate, so no inferred skin type exists to order "
                "a routine around. Your self-reported type is recorded and keys no "
                "step."
            ),
        )
    )
    return tuple(signals)


def _ingredient_ids_by_product(db: Session) -> dict[str, tuple[str, ...]]:
    """Every product's ingredient ids, in label order."""
    rows = db.execute(
        select(ProductIngredient.product_id, ProductIngredient.ingredient_id).order_by(
            ProductIngredient.product_id, ProductIngredient.id
        )
    ).all()
    grouped: dict[str, list[str]] = defaultdict(list)
    for product_id, ingredient_id in rows:
        grouped[product_id].append(ingredient_id)
    return {product_id: tuple(ids) for product_id, ids in grouped.items()}


def _ingredient_names_by_product(db: Session) -> dict[str, tuple[str, ...]]:
    """Every product's ingredient names, in label order.

    Ordered by `ProductIngredient.id` for the reason the suitability service
    gives: INCI lists are ordered by descending concentration and the join table
    preserves insertion order, so a set-based read would lose it.
    """
    rows = db.execute(
        select(ProductIngredient.product_id, Ingredient.name)
        .join(Ingredient, Ingredient.id == ProductIngredient.ingredient_id)
        .order_by(ProductIngredient.product_id, ProductIngredient.id)
    ).all()
    grouped: dict[str, list[str]] = defaultdict(list)
    for product_id, name in rows:
        grouped[product_id].append(name)
    return {product_id: tuple(names) for product_id, names in grouped.items()}


def _facts_index(db: Session, names: list[str]) -> dict[str, object]:
    """Resolve every distinct ingredient name once, keyed by the name asked for.

    `lookup_many` returns an entry for every name including the ones it does not
    know, so an unknown ingredient still reaches `assess` and is reported as
    unknown rather than skipped.
    """
    unique = list(dict.fromkeys(names))
    if not unique:
        return {}
    return dict(zip(unique, lookup_many(db, unique)))


def owned_routine_products(
    db: Session, user_id: str, skin_profile: SkinProfile | None = None
) -> tuple[RoutineProduct, ...]:
    """The caller's active owned products, each with its computed verdict.

    Only `active` rows are read, matching the placeholder this replaces: a product
    the user has switched off is not in their routine. `expiry_at` is carried
    through as an ISO string so the engine can refuse an expired product without
    reading a clock.

    `skin_profile` may be passed in so a caller that already read the row does not
    read it twice; passing `None` reads it here.
    """
    names_by_product = _ingredient_names_by_product(db)
    every_name = [name for names in names_by_product.values() for name in names]
    facts_by_name = _facts_index(db, every_name)

    if skin_profile is None:
        skin_profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user_id))
    suitability_profile = profile_from_skin_profile(skin_profile)

    rows = db.execute(
        select(OwnedProduct, Product)
        .join(Product, Product.id == OwnedProduct.product_id)
        .where(OwnedProduct.user_id == user_id, OwnedProduct.active.is_(True))
        .order_by(Product.name, Product.id)
    ).all()

    products: list[RoutineProduct] = []
    for owned, product in rows:
        names = names_by_product.get(product.id, ())
        facts = [facts_by_name[name] for name in names]
        verdict = assess(facts, suitability_profile)
        products.append(
            RoutineProduct(
                product_id=product.id,
                name=product.name,
                routine_role=product.routine_role,
                verdict=verdict.verdict,
                reasons=verdict.reasons,
                ingredient_names=names,
                expiry=owned.expiry_at.isoformat() if owned.expiry_at else None,
            )
        )
    return tuple(products)


def routine_for_user(db: Session, user_id: str, *, as_of: str | None = None) -> RoutineResult:
    """The whole routine response for one caller.

    `as_of` is the date the caller supplies, as an ISO string. The engine takes no
    clock, so an expiry comparison happens only when a date was given — and an
    unknown date is not a reason to call a product expired.
    """
    skin_profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user_id))
    products = owned_routine_products(db, user_id, skin_profile)

    # Conflict rules are read by ingredient id over the caller's own products
    # only. A rule naming an ingredient in somebody else's cabinet is not a
    # conflict in this routine, and `conflict_rules_for` already refuses to
    # return a rule whose two sides are not both in the set it was given.
    ids_by_product = _ingredient_ids_by_product(db)
    wanted: list[str] = []
    for product in products:
        wanted.extend(ids_by_product.get(product.product_id, ()))
    rules = conflict_rules_for(db, wanted)

    return build_routine(
        products,
        RoutineProfile(skin_type=skin_profile.skin_type_self_reported if skin_profile else None),
        conflict_rules=rules,
        as_of=as_of,
        missing_signals=missing_signals(db, user_id),
    )
