"""Product recommendations: what may be shown, and what may not be claimed.

Read this before changing anything in `ai/recommendation/`.

## The one rule

**A product the suitability engine could not assess is not a recommendation.**
It may be *listed*, with the reason it could not be assessed attached, and it is
returned in a separate bucket called `unassessed_products`. Nothing upgrades it
into `recommendations`, and no ordering makes it look like one.

The knowledge base ships empty, so today every product is unassessed and
`recommendations` is empty. That is the correct output, not a bug.

## What this engine is, and is not

It is a **deterministic filter over the public catalog**. No model is called, no
photograph is read, no embedding is computed, and there is therefore no mock and
no demo flag: there is no AI output here to label. The M3.7 suitability engine is
run over every candidate and its verdict decides which bucket a product lands in
— this module never re-derives a verdict and never softens one.

## The order is not a quality ranking

The response has no `score`, no `rating`, no `rank` and no `percent`, and
`extra="forbid"` means a future caller cannot add one. The list is ordered by
**structure** — does it fill a routine role the caller lacks, then name and id so
the response is deterministic — and every response says so in `notes`. Ordering
by quality would need a rating, and there is none.

## The signals that do not exist

Two of the signals this module is asked for cannot be computed in this
repository, and both are reported in `missing_signals` rather than scored as
neutral:

* **Rating.** There is no review or rating table. `Product.verified` is a
  catalog flag, not a rating, and using it as a proxy would be a silent
  substitution of one claim for another.
* **Bangladesh availability.** A product is only purchasable through a
  `SellerProduct` listing, a listing is created `PENDING_REVIEW`, and **no route
  in this repository ever approves one** — the admin surface decides seller
  *applications*, not listings. So no product can be established as available,
  and treating an unapproved listing as available would be a claim about stock
  that nothing supports.

The caller supplies these through `missing_signals` so the reason lives with the
code that measured it, not in a constant here that would go stale.

## Sponsored listings

`SellerProduct.is_sponsored` is never read. A recommendation list whose order
can be moved by a payment is a recommendation list that cannot be trusted, and
this module does not read listings at all, so the influence is impossible rather
than merely absent. A test reads this package's source to keep it that way.
"""

from __future__ import annotations

from ai.recommendation.engine import (
    ALREADY_OWNED,
    AVOID_VERDICT,
    BUDGET_CEILINGS,
    DEFAULT_LIMIT,
    DIVERSITY_CAP,
    MAX_LIMIT,
    MAX_LISTED,
    MAX_PER_BRAND,
    MAX_PER_ROLE,
    NO_INGREDIENTS_RECORDED,
    OKAY_VERDICT,
    OVER_BUDGET,
    PRICE_NOT_RECORDED,
    PRICE_NOT_USABLE,
    REASON_CODES,
    UNRECOGNISED_VERDICT,
    UNREVIEWED_INGREDIENTS,
    Candidate,
    ListedProduct,
    MissingSignal,
    OwnedProduct,
    RecommendationProfile,
    RecommendationResult,
    recommend,
)

__all__ = [
    "ALREADY_OWNED",
    "AVOID_VERDICT",
    "BUDGET_CEILINGS",
    "DEFAULT_LIMIT",
    "DIVERSITY_CAP",
    "MAX_LIMIT",
    "MAX_LISTED",
    "MAX_PER_BRAND",
    "MAX_PER_ROLE",
    "NO_INGREDIENTS_RECORDED",
    "OKAY_VERDICT",
    "OVER_BUDGET",
    "PRICE_NOT_RECORDED",
    "PRICE_NOT_USABLE",
    "REASON_CODES",
    "UNRECOGNISED_VERDICT",
    "UNREVIEWED_INGREDIENTS",
    "Candidate",
    "ListedProduct",
    "MissingSignal",
    "OwnedProduct",
    "RecommendationProfile",
    "RecommendationResult",
    "recommend",
]
