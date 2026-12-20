"""The database side of recommendations: a catalog, a profile, three buckets.

This module is the seam between the database and `ai/recommendation/engine.py`.
It exists so the engine stays pure — a function of candidates and a profile,
with no session and no ORM — and so that every candidate's verdict comes from
the one implementation of the suitability rules.

## The verdicts are computed, not copied

Each candidate's verdict is produced by calling M3.7's `assess` over that
product's catalog ingredients and the caller's own `SuitabilityProfile`. There
is no second set of rules here and no cached verdict column, because a stored
verdict is a claim about a product that can outlive the facts behind it.

## Why the ingredient facts are loaded once

`lookup` builds the alias map on each call, so calling it per product would
re-read the whole ingredient table once per product. This module collects every
ingredient name in the catalog first and resolves them in one pass, which is the
same answer for the same inputs and a fraction of the queries.

## The two missing signals are measured, not declared

`rating` and `availability` are reported through `missing_signals` with a reason
derived from the schema and the data at request time, not from a constant:

* If a table with a rating column appears, the reason changes from "there is no
  rating table" to "a rating column exists but this engine does not read it". A
  constant would have kept asserting the first and become false.
* If an approved, in-stock listing exists, the availability reason changes the
  same way. As of writing, none can: `POST /api/v1/seller/products` creates a
  listing `PENDING_REVIEW` and no route in this repository ever approves one,
  so the admin surface decides seller *applications* and nothing decides
  listings.

Neither signal is applied as a filter in either state. A filter that cannot be
evaluated would empty the list for a reason that is really an infrastructure gap,
and reporting the gap is the honest answer.

## What is never read

`SellerProduct` rows are read **only** to count approved in-stock listings for
the availability note. `is_sponsored` is never read and no listing ever
influences which bucket a product lands in or where it appears. A test asserts
that against this module's source.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.recommendation.engine import (
    Candidate,
    MissingSignal,
    OwnedProduct,
    RecommendationProfile,
    RecommendationResult,
    recommend,
)
from ai.suitability.engine import assess
from ai.suitability.service import profile_from_skin_profile
from backend.app.db.base import Base
from backend.app.db.models import (
    Brand,
    Ingredient,
    OwnedProduct as OwnedProductRow,
    Product,
    ProductCategory,
    ProductIngredient,
    SellerProduct,
    SkinProfile,
)
from backend.app.scanner.knowledge import IngredientFacts, lookup_many

__all__ = [
    "MISSING_SIGNAL_RATING",
    "MISSING_SIGNAL_AVAILABILITY",
    "recommend_for_user",
    "candidate_products",
    "missing_signals",
]


MISSING_SIGNAL_RATING = "rating"
MISSING_SIGNAL_AVAILABILITY = "availability"

# Column names that would make a rating computable. Checked against the live
# metadata rather than a hardcoded table name, so adding a review table under
# any of the obvious names is noticed instead of silently ignored.
_RATING_COLUMNS = frozenset({"rating", "stars", "star_rating", "score"})


def _ingredient_names_by_product(db: Session) -> dict[str, tuple[str, ...]]:
    """Every product's ingredient names, in label order.

    Ordered by `ProductIngredient.id` for the reason the suitability service
    gives: INCI lists are ordered by descending concentration and the join
    table preserves insertion order, so a set-based read would lose it.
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


def _facts_index(db: Session, names: list[str]) -> dict[str, IngredientFacts]:
    """Resolve every distinct ingredient name once, keyed by the name asked for.

    `lookup_many` returns an entry for every name including the ones it does not
    know, so an unknown ingredient still reaches `assess` and is reported as
    unknown rather than skipped.
    """
    unique = list(dict.fromkeys(names))
    if not unique:
        return {}
    facts = lookup_many(db, unique)
    return dict(zip(unique, facts))


def _owned_for(
    db: Session, user_id: str, names_by_product: dict[str, tuple[str, ...]]
) -> tuple[OwnedProduct, ...]:
    rows = db.execute(
        select(OwnedProductRow, Product)
        .join(Product, Product.id == OwnedProductRow.product_id)
        .where(OwnedProductRow.user_id == user_id, OwnedProductRow.active.is_(True))
        .order_by(OwnedProductRow.id)
    ).all()
    return tuple(
        OwnedProduct(
            product_id=product.id,
            name=product.name,
            routine_role=product.routine_role,
            ingredients=names_by_product.get(product.id, ()),
        )
        for _owned, product in rows
    )


def _rating_tables() -> tuple[str, ...]:
    return tuple(
        sorted(
            table_name
            for table_name, table in Base.metadata.tables.items()
            if any(column.name in _RATING_COLUMNS for column in table.columns)
        )
    )


def _approved_listing_count(db: Session) -> int:
    return len(
        db.scalars(
            select(SellerProduct.id).where(
                SellerProduct.status == "APPROVED", SellerProduct.stock > 0
            )
        ).all()
    )


def missing_signals(db: Session) -> tuple[MissingSignal, ...]:
    """The signals this engine cannot use, each with a reason read from the system.

    Both reasons are derived at request time. See the module docstring for why
    a constant would be the wrong shape.
    """
    signals: list[MissingSignal] = []

    rating_tables = _rating_tables()
    if rating_tables:
        reason = (
            f"A table with a rating column exists ({', '.join(rating_tables)}) but "
            "this engine does not read it, so no rating was used."
        )
    else:
        reason = (
            "There is no review or rating table in the schema, so no product has a "
            "rating to be ranked by."
        )
    signals.append(MissingSignal(signal=MISSING_SIGNAL_RATING, reason=reason))

    approved = _approved_listing_count(db)
    if approved:
        reason = (
            f"{approved} approved in-stock listing(s) exist, but this engine does "
            "not filter on them, so no product's availability was established."
        )
    else:
        reason = (
            "No approved in-stock listing exists. A listing is created "
            "PENDING_REVIEW and no route in this repository approves one, so no "
            "product can be established as available to buy."
        )
    signals.append(MissingSignal(signal=MISSING_SIGNAL_AVAILABILITY, reason=reason))

    return tuple(signals)


def candidate_products(
    db: Session, user_id: str
) -> tuple[tuple[Candidate, ...], RecommendationProfile]:
    """Every catalog product with its computed verdict, plus the caller's profile.

    Returns the candidates and the profile together because they are read from
    the same two tables and separating them would mean reading `SkinProfile`
    twice.
    """
    names_by_product = _ingredient_names_by_product(db)
    every_name = [name for names in names_by_product.values() for name in names]
    facts_by_name = _facts_index(db, every_name)

    skin_profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user_id))
    suitability_profile = profile_from_skin_profile(skin_profile)

    brands = {row.id: row.name for row in db.scalars(select(Brand)).all()}
    categories = {row.id: row.name for row in db.scalars(select(ProductCategory)).all()}

    candidates: list[Candidate] = []
    for product in db.scalars(select(Product).order_by(Product.name, Product.id)).all():
        names = names_by_product.get(product.id, ())
        facts = [facts_by_name[name] for name in names]
        verdict = assess(facts, suitability_profile)
        candidates.append(
            Candidate(
                product_id=product.id,
                name=product.name,
                brand=brands.get(product.brand_id) if product.brand_id else None,
                category=categories.get(product.category_id) if product.category_id else None,
                routine_role=product.routine_role,
                price=product.price,
                ingredients=names,
                verdict=verdict.verdict,
                reasons=verdict.reasons,
                notes=verdict.notes,
            )
        )

    profile = RecommendationProfile(
        budget_range=skin_profile.budget_range if skin_profile else None,
        owned=_owned_for(db, user_id, names_by_product),
    )
    return tuple(candidates), profile


def recommend_for_user(db: Session, user_id: str, *, limit: int) -> RecommendationResult:
    """The whole recommendation response for one caller.

    Nothing is persisted: a recommendation list is derived from the catalog and
    the caller's own profile, and storing it would create a durable record of
    what we told a named person to put on their skin.
    """
    candidates, profile = candidate_products(db, user_id)
    return recommend(candidates, profile, missing_signals=missing_signals(db), limit=limit)
