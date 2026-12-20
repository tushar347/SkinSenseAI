# The routine: what to layer, in what order, and what was not placed

> M3.9. Read this before changing anything in `ai/routine/`.

## The one rule

**A step appears in the routine only when its position can be justified, and a
product that cannot be justified is reported rather than placed.**

The knowledge base ships **empty**, so today most products are not placed and
both `morning` and `evening` are usually empty. That is the correct output, not
a bug. The failure this design exists to prevent is a template that fills itself
from whatever the user owns and returns a confident-looking plan on the strength
of the database's silence.

This replaced a placeholder at `GET /api/v1/routine` in `backend/app/api/routes.py`
that mapped owned products onto roles, attached a fixed explanation, and checked
no conflicts at all. Because the knowledge base was empty, "checked nothing" was
its *normal* case rather than an edge case, so it told every user their routine
was fine.

## The four things a product can end as

| Outcome | Meaning |
|---|---|
| Placed in `morning` and/or `evening` | The role is known, the verdict is `GOOD` or `OKAY`, nothing held it back. |
| `unplaced_products` with a `reason_code` | Something specific is true and sayable. Every entry carries a code and an explanation. |
| `enforced_conflicts` | A **reviewed** rule held a pairing apart. Names its source and confidence. |
| `unreviewed_conflicts` | A pairing the knowledge base has heard of and cannot back up. **Reported, not enforced.** |

`unplaced_products` is not a rejection list. `INSUFFICIENT_EVIDENCE` is the code
for most products today, and it means nothing is known — not that anything is
wrong. A product that silently vanished from a routine would read as a verdict on
it, which is why the section is visible without a click.

## Why the layer order is a constant

Thinnest to thickest is a property of the **role**, not of a product. `LAYER_ORDER`
is a table keyed by role, and no product attribute other than its role can move a
step. That is why the explanation says "The position comes from the role, not
from this product" — a reader who is not told where the order came from will
assume it is a judgement about the product.

A role outside `LAYER_ORDER` is never placed. An unrecognised role is not a role
with no position; guessing one would invent a step.

Tie-breaks between two products with the same role are name then id, so the
output is deterministic. They are not a ranking, because no quality signal exists
to rank by.

## Why conflict checking is asymmetric

A conflict rule is the highest-stakes row in the knowledge base: it is what stops
a user putting two products on their face at once.

A **reviewed** rule — a source *and* a stated confidence — blocks the pairing. An
**unreviewed** rule is reported in `unreviewed_conflicts` and enforces nothing.
Both halves matter:

* Enforcing an unsourced rule would forbid a user from using two products they
  own on the strength of a rumour with a database row.
* Hiding an unsourced rule would conceal a known gap.

A **reviewed rule with an unrecognised `rule_code`** also enforces nothing.
"Reviewed" says the *statement* has a source; it does not say this engine knows
what the statement means. The codes that enforce are declared in
`CONFLICT_RULE_CODES` and are all layering statements.

## Why a conflict blocks one product, not both

A conflict makes the *pairing* unusable, not the products. The product with the
earlier layer position keeps its slot and the later one is held back, so a user is
never told to throw away a product because of what it might be layered with.
Which of the two is blocked is decided by layer order and then name — never by a
score.

The block is keyed on **(product, period)**, not on the product alone, because a
pairing only exists in a period where both products appear. A serum and an
evening-only exfoliant never meet in the morning, so blocking the serum from the
morning as well would remove a step that has nothing to do with the rule. An
earlier version of the engine got this wrong, and a test now pins it.

A product held back from *every* period it occupies does not supply its role, so
a routine whose sunscreen was held back reports that it has no sunscreen.

## Why the profile changes nothing today

`RoutineProfile` carries a self-reported `skin_type` and nothing else, and no rule
reads it. The M3.3 classifier abstains by default and M3.5 refuses skin tone, so
there is no inferred type to order a routine around, and a routine that reordered
itself around a self-reported type would be a claim this package has no evidence
to make. A test pins that passing a profile changes the output by nothing at all.

## The two signals that do not exist

Both are reported in `missing_signals` with a reason derived at request time:

* **Feedback adaptation.** The roadmap asks a routine to adapt to feedback. No
  table anywhere in the schema records whether a step suited a user, so there is
  nothing to adapt from. The detector requires a table that is **user-scoped** —
  it must have a `user_id` column or a foreign key to `users` — and not merely a
  column with a feedback-like name. Without that requirement the detector matched
  `image_quality_results` on its `accepted` column and told the caller "a table
  that could hold feedback exists (image_quality_results)", which is false, and
  false in the direction that implies an adaptation was possible when none was.
  `image_quality_results` is a capture-gate measurement attached to a scan.
* **Inferred skin type.** Reported with the reason, because a reader who is not
  told will assume a personalisation happened.

## Why the engine reads no clock

The weekly schedule is weekdays, not dates, and expiry is compared against a
caller-supplied `as_of`. A date-stamped routine would tell a user something
different depending on when they asked, which would make the output untestable
and the reason invisible.

`as_of` is typed `date`, not `str`. A string would be accepted and then compared
as text: `"not-a-date"` sorts after every recorded expiry, so every product would
look expired, and `"2026-1-5"` compares lexicographically against `"2026-12-20"`
and gets the answer wrong. A malformed value is a 422.

## What is deliberately absent

**No score, no rating, no rank, no percent, no frequency** — in the result type
or in the serialised form. A routine is a sequence, and a sequence has an order
without needing a number. A per-user frequency field would be exactly the kind of
number that gets tuned without data, and deciding how often somebody should use
an exfoliant is a clinical judgement this package has no evidence to make.

**No photograph is read and no model is called.** Asserted by reading the AST of
every file in `ai/routine/`.

**Nothing is persisted.** A routine is derived from what the user owns, the
knowledge base and their own profile. Storing it would create a durable record of
what we told a named person to put on their skin, and would go stale the moment a
knowledge-base fact was corrected.

## The endpoint

`GET /api/v1/routine?as_of=YYYY-MM-DD`

| Field | Meaning |
|---|---|
| `morning`, `evening` | Placed steps in layer order. |
| `unplaced_products` | Every owned product not in the routine, each with a `reason_code`. |
| `enforced_conflicts` | Reviewed pairings that held a step back, with source and confidence. |
| `unreviewed_conflicts` | Pairings with no source or no stated confidence. |
| `missing_roles` | Steps a minimal routine would have that this one does not. |
| `missing_signals` | What the engine could not use, with a reason read from the system. |
| `notes` | Plain-language statements about what happened. |
| `not_medical_advice` | The notice, on every response. |

`extra="forbid"` on every response model is what stops a future caller adding a
`score` or a `frequency` next to the steps.

The path stayed at `/api/v1/routine`, so it is unaffected by the
`/api/v1/products/{product_id}` shadowing trap documented in
`docs/recommendation.md`.

## Status

| Piece | State |
|---|---|
| Engine, layer order, periods, weekly schedule, expiry | Built, tested |
| Conflict checking | Built. Reviewed rules enforce; unreviewed rules are reported only. |
| Verdicts | Computed per request by M3.7 — never copied, never cached. |
| Feedback adaptation | **Absent.** No user-scoped feedback table exists; reported in `missing_signals`. |
| Inferred skin type | **Absent.** M3.3 abstains by default; reported in `missing_signals`. |
| Placed steps today | **Usually none**, because the knowledge base ships empty. |
| Tests | 63 unit + 35 endpoint |
