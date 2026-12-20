# Recommendations: three buckets, and no ranking

> M3.8. Read this before changing anything in `ai/recommendation/`.

## The one rule

**A product the suitability engine could not assess is not a recommendation.**
It is listed in a separate bucket called `unassessed_products`, with the reason
it could not be assessed attached. Nothing upgrades it into `recommendations`,
and no ordering makes it look like one.

The knowledge base ships **empty**, so today every product is unassessed and
`recommendations` is empty. That is the correct output, not a bug. The failure
this design exists to prevent is a ranker that treats "we could not assess it"
as "assessed and fine" — which is the same confusion M3.7 refuses inside a
single verdict, and is worse across a list, because a list reads as an
endorsement.

## The buckets

| Bucket | Meaning |
|---|---|
| `recommendations` | The suitability engine returned `GOOD`, the price is recorded and usable, it is within the stated ceiling, and it survived the diversity cap. |
| `not_recommended` | Something specific and sayable is true about this product. Every entry carries a `reason_code`. |
| `unassessed_products` | The knowledge base could not support a verdict. **Not** a recommendation and not an exclusion — nothing argued against it, we simply do not know. |

Only a `GOOD` verdict can enter `recommendations`. `OKAY` is listed in
`not_recommended` rather than recommended: a user should read the reasons before
deciding, and a bucket called "recommended" is not where a caution belongs.

An unrecognised verdict is never recommended. A future verdict must be a
reviewed decision in `ai/recommendation/engine.py`, not a silent fall-through.

## The order is not a quality ranking

The order is `(fills a routine role the caller lacks, name, id)` — structural
and deterministic — and every response says so in `notes`. The response has no
`score`, no `rating`, no `rank` and no `percent`, and `extra="forbid"` on every
model means a future caller cannot add one.

There is no quality signal to rank by. Sorting by price would put the cheapest
product first as though cheapness were the thing being recommended; sorting by
ingredient overlap would rank one product above another on the strength of
ingredients that may have no reviewed facts at all.

## The two signals that do not exist

Both are reported in `missing_signals`, each with a reason read from the system
**at request time** rather than from a constant, so the day a rating table or an
approved listing exists the reason changes instead of staying false.

* **Rating.** There is no review or rating table. `Product.verified` is a
  catalog flag, not a rating, and using it as a proxy would be a silent
  substitution of one claim for another.
* **Bangladesh availability.** A product is only purchasable through a
  `SellerProduct` listing. A listing is created `PENDING_REVIEW`, and **no route
  in this repository ever approves one** — the admin surface decides seller
  *applications*, not listings. So no product can be established as available,
  and treating an unapproved listing as available would be a claim about stock
  that nothing supports.

Neither is applied as a filter in either state. A filter that cannot be
evaluated would empty the list for a reason that is really an infrastructure
gap, and reporting the gap is the honest answer.

## Content similarity is reported, never scored

Each entry names the owned product it shares the most ingredient names with, and
lists the names shared. That is a statement about the catalog. It is **not** a
statement that either product suits the caller, which is why it never affects the
order — the shared ingredients are frequently the ones with no reviewed facts at
all, and exactly where a "similarity score" would launder silence into a
ranking.

## The budget has four states, not two

`SkinProfile.budget_range` is free text in the schema, so an unrecognised value
is possible and must not be silently treated as "any".

| `budget_state` | Meaning |
|---|---|
| `CEILING_APPLIED` | A ceiling was applied and the price was checked. |
| `NO_CEILING` | The profile states no upper limit (`ANY`, `ABOVE_4000`). |
| `NOT_STATED` | The profile states no budget. **The price was not checked.** |
| `UNRECOGNISED` | The value is not one this engine knows. **The price was not checked.** |

A budget that was never stated is not a budget that was satisfied, and the
response says which of the two happened.

## The diversity cap is a shape constraint

At most `MAX_PER_BRAND` (2) products from one brand and `MAX_PER_ROLE` (2) for
one routine role. A list of five near-identical products is not five
recommendations.

A product held back by the cap is reported in `not_recommended` with
`DIVERSITY_CAP` and an explanation saying plainly that being held back is a
limit on the list and not a judgement about the product. A product with no brand
is never capped by brand — an unknown brand is not a shared brand.

## Sponsored listings are never read

`SellerProduct.is_sponsored` is never read. The engine is pure — no session, no
ORM — so it never sees a listing at all and the influence is impossible rather
than merely absent. The service reads `SellerProduct` **only** to count approved
in-stock listings for the availability note, and no listing ever influences which
bucket a product lands in or where it appears. Two tests read the AST to keep it
that way; a text search would fail for the wrong reason, because the docstrings
name the field on purpose.

## Nothing here reads a photograph or calls a model

Every candidate's verdict is produced by calling M3.7's `assess` over that
product's catalog ingredients and the caller's own `SuitabilityProfile`. There
is no second set of rules, no cached verdict column — a stored verdict is a
claim about a product that can outlive the facts behind it — no photograph, no
embedding and no model. There is therefore **no mock and no demo flag**: a
`result_source` or `is_mock` field would be a claim about a computation that
does not exist.

The profile is self-reported only. `SkinProfile` has no tone column (M3.5
refused it) and the skin-type classifier abstains by default, so there is no
inference path to feed here.

## The endpoint

`GET /api/v1/recommendations?limit=10` — `limit` is bounded `1..50` and is
validated by FastAPI rather than clamped, so an out-of-range value is a 422 and
not a silently reduced request.

- **Nothing is persisted.** A recommendation list is derived from the catalog
  and the caller's own profile, recomputable on demand. Storing it would create
  a durable record of what we told a named person to put on their skin, with no
  retention rule and no deletion path.
- **No photograph is read and no model is called.**
- **Authenticated, not role-gated, not consent-gated.** It reads the caller's
  own `SkinProfile` and `OwnedProduct` rows plus the public catalog, so there is
  no privileged capability for a role to protect and no new processing of
  personal data.
- **Its own rate-limit bucket**, `product_recommendations` (30 / 300 s). A
  recommendation request reads the whole catalog and runs the suitability rules
  over every product — a different cost from a single-product question, and
  sharing a bucket would refuse one capability for a reason that has nothing to
  do with it.

### Why the path is not under `/products`

`GET /api/v1/products/recommendations` is **unreachable**. Starlette matches
routes in registration order and `GET /api/v1/products/{product_id}` is
registered first, so it matches `recommendations` as a product id and answers
404. `POST /api/v1/products/suitability` never hit this only because the
catch-all is GET-only.

Registering this router before the catalog router would work, and would leave a
dependency on the order of two `include_router` calls that nothing in the code
states — so the next person to reorder them, or to add a static GET under
`/products/`, reintroduces the same silent 404. The path is
`/api/v1/recommendations` instead: it is derived from the caller's own profile
and cabinet rather than being a product resource, and the address says so.

**This trap is still live for any future static `GET` under
`/api/v1/products/`.** The fix when it is hit is the same one, not a
reordering.

## Status

| Piece | State |
|---|---|
| Engine, buckets, budget, diversity, ordering | Built, tested (54 unit + 30 endpoint tests) |
| Verdicts | Computed per request by M3.7 — never copied, never cached |
| Rating signal | **Absent.** No review or rating table exists; reported in `missing_signals`. |
| Bangladesh availability | **Absent.** No route approves a `SellerProduct` listing; reported in `missing_signals`. |
| Listing approval | **Not built.** M4-2 owns it. |
| `recommendations` output today | **Empty**, because the knowledge base ships empty. |
