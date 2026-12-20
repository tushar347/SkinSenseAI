"""Product suitability: Good / Okay / Avoid, and the evidence behind each.

Read this before changing anything in `ai/suitability/`.

## The one rule

**A verdict is only as strong as the evidence behind it, and "no evidence" is a
verdict of `INSUFFICIENT_EVIDENCE`, not `GOOD`.**

The tempting shape is a scorer that starts at a neutral score and subtracts for
flagged ingredients, so a product whose ingredients are all unknown comes out
`GOOD`. That is wrong in a way that is invisible until somebody is harmed: the
knowledge base ships empty, so *every* product would be `GOOD`, and a user with
a documented sensitivity would be told a product suits them on the strength of
the database's silence.

So `INSUFFICIENT_EVIDENCE` is a real outcome, it is reported with the reason, and
the engine refuses to upgrade it into `GOOD` no matter how few flags it found.

## Why the verdict is per-product, not per-ingredient

An ingredient's flag is a property of the ingredient. Whether it matters is a
property of the *person*: a `CAUTION` pregnancy flag is not a concern for
someone who is not pregnant, and a `HIGH` irritancy flag is a different matter
for someone who has told us their skin reacts. The engine therefore takes a
`SuitabilityProfile` — self-reported, never inferred from a photograph — and
applies rules that say which flags matter to *this* profile.

## Why nothing here reads a photograph

The profile is self-reported only. `skin_type_self_reported` and
`sensitivity_self_reported` come from the user. The M3.3 classifier abstains by
default and the M3.5 lighting estimator refuses skin tone, so there is no
inference path to feed here, and inventing one would put a model's guess about
somebody's skin into a verdict about a product they are holding.

## The verdict vocabulary

| Verdict | Meaning |
|---|---|
| `GOOD` | Reviewed evidence exists for every ingredient that mattered, and nothing argued against the product for this profile. |
| `OKAY` | Reviewed evidence exists and something warrants attention, but nothing is a reason to avoid the product. |
| `AVOID` | A reviewed fact says this profile should not use this product. |
| `INSUFFICIENT_EVIDENCE` | The knowledge base cannot support a verdict. **Not** a synonym for "fine". |

`AVOID` and `OKAY` both require reviewed evidence. An unreviewed ingredient can
never produce either — it can only make the verdict `INSUFFICIENT_EVIDENCE`,
because "we found nothing" and "we looked and found nothing" are different
claims and only the second one supports a judgement.

## What the explanations must contain

Every verdict carries `reasons`, and every reason carries the ingredient, the
flag, the value and — for anything that moved the verdict — the source and the
confidence. A reason that cannot name its source is not an explanation, it is an
assertion, and a user cannot check an assertion.
"""

from __future__ import annotations

__all__ = ["VERDICTS", "INSUFFICIENT_EVIDENCE", "GOOD", "OKAY", "AVOID"]

GOOD = "GOOD"
OKAY = "OKAY"
AVOID = "AVOID"
INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

VERDICTS: tuple[str, ...] = (GOOD, OKAY, AVOID, INSUFFICIENT_EVIDENCE)
