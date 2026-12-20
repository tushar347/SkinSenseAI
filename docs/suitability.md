# Product suitability: Good / Okay / Avoid, and the evidence behind each

> M3.7. Read this before changing anything in `ai/suitability/`.

## The one rule

**A verdict is only as strong as the evidence behind it, and "no evidence" is a
verdict of `INSUFFICIENT_EVIDENCE`, not `GOOD`.**

The tempting shape is a scorer that starts at a neutral score and subtracts for
flagged ingredients, so a product whose ingredients are all unknown comes out
`GOOD`. That is wrong in a way that is invisible until somebody is harmed: the
knowledge base ships **empty**, so every product would be `GOOD`, and a user
with a documented sensitivity would be told a product suits them on the strength
of the database's silence.

So `INSUFFICIENT_EVIDENCE` is a real outcome, it is reported with the reason,
and nothing upgrades it into `GOOD`.

## The verdict vocabulary

| Verdict | Meaning |
|---|---|
| `GOOD` | Reviewed evidence exists for every ingredient that mattered, and nothing argued against the product for this profile. |
| `OKAY` | Reviewed evidence exists and something warrants attention, but nothing is a reason to avoid the product. |
| `AVOID` | A reviewed fact says this profile should not use this product. |
| `INSUFFICIENT_EVIDENCE` | The knowledge base cannot support a verdict. **Not** a synonym for "fine". |

`AVOID` and `OKAY` both require reviewed evidence. An unreviewed ingredient can
never produce either — it can only make the verdict `INSUFFICIENT_EVIDENCE`,
because "we found nothing" and "we looked and found nothing" are different claims
and only the second one supports a judgement.

**`AVOID` survives the unknown-ingredient override; `GOOD` and `OKAY` do not.** A
sourced reason to avoid a product is not weakened by other ingredients being
unknown, and suppressing it would be the more dangerous failure.

## Why the verdict is per-product, not per-ingredient

An ingredient's flag is a property of the ingredient. Whether it matters is a
property of the *person*. A `CAUTION` pregnancy flag is not a concern for
someone who is not pregnant, and a `HIGH` irritancy flag is a different matter
for someone who has told us their skin reacts.

## Why nothing here reads a photograph

`SuitabilityProfile` is built **only** from `SkinProfile`'s self-reported
columns:

| Column | Use |
|---|---|
| `skin_type_self_reported` | passed through; no rule keys on it today |
| `sensitivity_self_reported` | decides whether a caution escalates to avoid |
| `primary_concerns` | decides whether a comedogenicity flag is relevant |
| `notes` | not read |

The M3.3 classifier abstains by default and M3.5 refuses skin tone, so there is
no inference path to feed here. Adding one would put a model's guess about
somebody's skin into a verdict about a product they are holding.

## The pregnancy gap, stated rather than hidden

`SkinProfile` has no pregnancy column, so `pregnant` is `NOT_ASKED` for every
user today. That is a deliberate gap: storing pregnancy status is a new category
of health-adjacent data about an identified person, it needs a retention rule and
a deletion path, and no rule requires it to produce a correct verdict for anyone
else.

The consequence is stated in the response — `skipped_checks` says the pregnancy
check did not run, which is materially different from it running and finding
nothing. A response that cannot say which happened lets a reader assume the
reassuring one.

## The rules

Each rule is a function of `(ingredient facts, profile)` returning a `Reason` or
`None`. They are separate rather than one scoring loop, because a rule that
fires must be explainable on its own.

| Rule | Fires when | Severity |
|---|---|---|
| `pregnancy_avoid` | profile says pregnancy is relevant, flag is `AVOID` | `AVOID` |
| `pregnancy_caution` | profile says pregnancy is relevant, flag is `CAUTION` | `OKAY` |
| `sensitivity_avoid` | flag is `AVOID` | `AVOID` |
| `sensitivity_caution` | flag is `CAUTION` | `OKAY`, or `AVOID` for a sensitive profile |
| `irritancy_high` | flag is `HIGH` | `OKAY`, or `AVOID` for a sensitive profile |
| `irritancy_moderate_for_sensitive_profile` | flag is `MODERATE` and the profile is sensitive | `OKAY` |
| `comedogenicity` | flag is `MODERATE`/`HIGH` **and** the profile lists a concern it speaks to | `OKAY`, or `AVOID` for a sensitive profile with `HIGH` |

Every rule except the unknown-ingredient override requires `facts.reviewed`.
Checking that in one place (`_reviewed`) is what stops a future rule from reading
`facts.irritancy == "HIGH"` on an unreviewed row and reporting it as though it
had a source.

**The verdict is the maximum severity, not an average.** An average would let one
`AVOID` be outvoted by three harmless ingredients.

**Every fired rule is reported, not just the worst one.** A user should see both
the pregnancy caution and the irritancy note.

## What is deliberately absent

**No numeric score.** A score invites a threshold, a threshold invites tuning,
and a tuned threshold on a knowledge base that ships empty is a number nobody can
justify. The response schema has no `score`, `rating`, `rank` or `percent` field,
and `extra="forbid"` means a future caller cannot add one silently.

## The endpoint

`POST /api/v1/products/suitability` takes either a `product_id` or a list of
ingredient names — never both, never neither — and returns one response shape.

- **Nothing is persisted.** A verdict is derived data, recomputable on demand.
  Storing it would create a durable record of "we told this user to avoid this
  product" with no retention rule and no deletion path.
- **No photograph is read and no model is called.** The profile is
  self-reported, the ingredients come from the catalog or the caller, and the
  rules are deterministic.
- **Authenticated, not role-gated, not consent-gated.** It reads the caller's own
  `SkinProfile` and either the public catalog or names the caller supplied, so
  there is no privileged capability for a role to protect, and it creates no new
  processing of personal data.
- **Its own rate-limit bucket**, `product_suitability`. A suitability question
  reads the catalog and runs six rules — a different cost from a scan, and
  sharing a bucket would refuse one capability for a reason that has nothing to
  do with it.

## Status

| Piece | State |
|---|---|
| Rules engine, verdicts, explanations | Built, tested (44 unit + 25 endpoint tests) |
| Knowledge base content | **Empty.** Every product returns `INSUFFICIENT_EVIDENCE` until an owner supplies sourced ingredient facts. The engine is correct; the evidence is absent, and the verdict says so rather than filling the gap. |
| Pregnancy profile field | **Not built**, deliberately — see above. Every response reports the check as skipped. |
