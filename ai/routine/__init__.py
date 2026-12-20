"""Routine building: what to put on, in what order, and what never to layer.

Read this before changing anything in `ai/routine/`.

## The one rule

**A routine step is only as strong as the evidence that put it there, and an
empty knowledge base produces an empty routine with a stated reason — not a
reassuring default routine.**

The tempting shape is a template: "cleanser, then treatment, then moisturiser,
then sunscreen", filled from whatever the user owns. That is wrong in the way
M3.7 and M3.8 are wrong: it produces a confident-looking plan on the strength of
the database's silence. The knowledge base ships empty, so a template would tell
every user their routine is fine while checking nothing.

So a step is placed only when its position can be justified, and a placement the
knowledge base cannot support is reported in `unplaced_products` with a reason.

## Why the order is a fact about the category, not a judgement about the product

Layering order — thinnest to thickest, sunscreen last in the morning — is a
property of the *role*, and it is the same for every product with that role. It
is not a score, and it does not depend on which brand the user bought. That is
why `LAYER_ORDER` is a constant table keyed by role and why no product attribute
other than its role can change its position.

## Why conflict checking is the part that can hurt somebody

A conflict rule is a statement that two ingredients should not be layered. It is
the highest-stakes row in the knowledge base, because it is what stops a user
from putting two products on their face at once. An **unsourced** conflict rule
must therefore never forbid anything: `conflict_rules_for` already requires a
source and a stated confidence before a rule counts as reviewed, and this
package checks `reviewed` again before acting on a rule.

An unreviewed rule is reported, not hidden and not enforced — a user who owns two
products that a rumour says conflict should be able to see that the system has
heard of the pairing and cannot back it up.

## What is deliberately absent

**No score, no rating, no rank, no percent** — the same rule as M3.8, and for the
same reason. A routine is a sequence of steps, and a sequence has an order
without needing a number.

**No photograph is read and no model is called.** The skin-type classifier
abstains by default, the lighting estimator refuses skin tone, and a routine
built from a model's guess about somebody's skin would be a claim the rest of
this repository refuses to make.

**Weekly scheduling is derived from the role, never prescribed.** A role that is
used daily is scheduled daily; a role that is not daily is scheduled on stated
weekdays. There is no per-user frequency recommendation, because deciding how
often somebody should use an exfoliant is a clinical judgement this package has
no evidence to make.
"""

from __future__ import annotations

__all__ = [
    "ROUTINE_ROLES",
    "MORNING",
    "EVENING",
    "PERIODS",
    "ROUTINE_KEPT",
    "ROUTINE_NOT_PLACED",
    "ROUTINE_BLOCKED",
]


# The roles this package understands. A product whose `routine_role` is outside
# this set is never placed: an unrecognised role is not the same as a role with
# no schedule, and guessing a position for it would be inventing a step.
ROUTINE_ROLES: tuple[str, ...] = (
    "CLEANSER",
    "TONER",
    "TREATMENT",
    "EXFOLIANT",
    "SERUM",
    "MOISTURIZER",
    "SUN_PROTECTION",
    "OIL",
    "MASK",
)

MORNING = "MORNING"
EVENING = "EVENING"
PERIODS: tuple[str, ...] = (MORNING, EVENING)

# The three states a product can end in. `KEPT` is a placement; `NOT_PLACED` is
# an absence we can explain; `BLOCKED` is a conflict we can source.
ROUTINE_KEPT = "KEPT"
ROUTINE_NOT_PLACED = "NOT_PLACED"
ROUTINE_BLOCKED = "BLOCKED"
