"""The suitability rules: which flags matter to which profile, and what they imply.

Each rule is a small function of `(ingredient facts, profile)` returning a
`Reason` or `None`. They are deliberately separate rather than one scoring loop,
because a rule that fires must be explainable on its own — the user is told
"this ingredient carries a pregnancy caution" and the rule that decided it must
be readable without reading the other seven.

## The rules, and what each one refuses to do

**`pregnancy_caution` / `pregnancy_avoid`** — fires only when the profile says
`pregnant_or_trying`. It does **not** fire for everyone: telling every user to
avoid a product because of a pregnancy flag would be a false positive that
trains people to ignore the verdict, and telling a pregnant user nothing would be
worse. The profile field is self-reported and optional; when it is unset, no
pregnancy rule fires and the response says the check was skipped, because "not
asked" and "asked and clear" are different.

**`sensitivity_caution` / `sensitivity_avoid`** — fires on the ingredient's
`sensitivity_flag`. The profile's `sensitivity_self_reported` decides whether the
caution escalates to avoid: a `CAUTION` flag is `OKAY` for most people and
`AVOID` for someone who has told us their skin reacts.

**`irritancy`** — a `HIGH` irritancy is `OKAY` for a profile with no sensitivity
and `AVOID` for one with `HIGH` self-reported sensitivity. `MODERATE` is `OKAY`
for the sensitive profile and noted for everyone else.

**`comedogenicity`** — only relevant when the profile reports a concern the flag
speaks to (`acne`, `blackheads`, `clogged_pores`, `oily`). A `HIGH`
comedogenicity flag on a product for someone with no such concern is not a
reason to avoid it, and firing anyway would make the verdict noise.

**`no_reviewed_evidence`** — the rule that makes the whole design honest. It
counts ingredients with no reviewed facts and, when *any* exists, forces
`INSUFFICIENT_EVIDENCE`. It fires last so the other rules' reasons are still
reported: a user should see both "this contains a pregnancy-caution ingredient"
and "we could not review three others".

## What is deliberately absent

No numeric score. A score invites a threshold, a threshold invites tuning, and a
tuned threshold on a knowledge base that ships empty is a number nobody can
justify. The verdict is the maximum severity any rule produced, which is
explainable without arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY
from backend.app.scanner.knowledge import UNKNOWN, IngredientFacts

__all__ = [
    "Reason",
    "SuitabilityProfile",
    "SuitabilityVerdict",
    "assess",
    "RULES",
    "PREGNANT_VALUES",
    "SENSITIVITY_VALUES",
    "COMEDOGENICITY_CONCERNS",
    "SKIPPED_CHECKS",
]


# --- the profile -------------------------------------------------------------


# What the profile's pregnancy field may say. `NOT_ASKED` is the default and is
# not the same as `NO`: the first means no rule ran, the second means a rule ran
# and found nothing.
PREGNANT_VALUES: tuple[str, ...] = ("NOT_ASKED", "NO", "YES", "TRYING")

# Self-reported sensitivity. `UNKNOWN` is the default: the user has not said, so
# no sensitivity escalation happens, and the response says the check was skipped.
SENSITIVITY_VALUES: tuple[str, ...] = ("UNKNOWN", "NONE", "LOW", "MODERATE", "HIGH")

# Concerns a comedogenicity flag speaks to. A `HIGH` comedogenicity ingredient in
# a product for someone with none of these is not a reason to avoid it.
COMEDOGENICITY_CONCERNS: frozenset[str] = frozenset(
    {"acne", "blackheads", "clogged_pores", "oily", "congestion"}
)


@dataclass(frozen=True)
class SuitabilityProfile:
    """What the engine needs to know about a person, all of it self-reported.

    Nothing here is inferred from a photograph. `SkinProfile` has no tone column
    (deliberately — see M3.5), and the skin-type classifier abstains by default,
    so there is no inference path to feed this and inventing one would put a
    model's guess about somebody's skin into a verdict about a product.
    """

    skin_type: str | None = None
    sensitivity: str = "UNKNOWN"
    concerns: tuple[str, ...] = ()
    pregnant: str = "NOT_ASKED"

    @property
    def is_sensitive(self) -> bool:
        return self.sensitivity in ("MODERATE", "HIGH")

    @property
    def highly_sensitive(self) -> bool:
        return self.sensitivity == "HIGH"

    @property
    def pregnancy_relevant(self) -> bool:
        return self.pregnant in ("YES", "TRYING")

    @property
    def has_comedogenicity_concern(self) -> bool:
        return any(concern.casefold() in COMEDOGENICITY_CONCERNS for concern in self.concerns)


# --- the reasons and the verdict --------------------------------------------


@dataclass(frozen=True)
class Reason:
    """One thing the engine noticed, with everything needed to check it.

    `severity` is the verdict this reason alone would justify. `source` and
    `confidence` travel with it because a reason that cannot name where it came
    from is not an explanation — it is an assertion, and a user cannot check an
    assertion.
    """

    rule: str
    ingredient: str
    flag: str
    value: str
    severity: str
    explanation: str
    source: str | None = None
    confidence: str = UNKNOWN

    def to_dict(self) -> dict[str, object]:
        return {
            "rule": self.rule,
            "ingredient": self.ingredient,
            "flag": self.flag,
            "value": self.value,
            "severity": self.severity,
            "explanation": self.explanation,
            "source": self.source,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class SuitabilityVerdict:
    """The answer, the reasons, and the checks that never ran.

    `skipped_checks` is not decoration. A pregnancy check that did not run
    because nobody asked is materially different from one that ran and found
    nothing, and a response that cannot say which one happened lets a reader
    assume the reassuring one.
    """

    verdict: str
    reasons: tuple[Reason, ...]
    unknown_ingredients: tuple[str, ...]
    unreviewed_ingredients: tuple[str, ...]
    skipped_checks: tuple[str, ...]
    notes: tuple[str, ...] = ()

    @property
    def is_avoid(self) -> bool:
        return self.verdict == AVOID

    def to_dict(self) -> dict[str, object]:
        return {
            "verdict": self.verdict,
            "reasons": [reason.to_dict() for reason in self.reasons],
            "unknown_ingredients": list(self.unknown_ingredients),
            "unreviewed_ingredients": list(self.unreviewed_ingredients),
            "skipped_checks": list(self.skipped_checks),
            "notes": list(self.notes),
        }


# --- the rules ---------------------------------------------------------------


Rule = Callable[[IngredientFacts, SuitabilityProfile], Reason | None]


def _reason(
    facts: IngredientFacts,
    *,
    rule: str,
    flag: str,
    value: str,
    severity: str,
    explanation: str,
) -> Reason:
    return Reason(
        rule=rule,
        ingredient=facts.name,
        flag=flag,
        value=value,
        severity=severity,
        explanation=explanation,
        source=facts.source,
        confidence=facts.confidence,
    )


def _reviewed(facts: IngredientFacts) -> bool:
    """Every rule except `no_reviewed_evidence` requires reviewed facts.

    An unreviewed flag is `UNKNOWN`, and an `UNKNOWN` cannot support `OKAY` or
    `AVOID`. Checking this in one place is what stops a future rule from reading
    `facts.irritancy == "HIGH"` on an unreviewed row and reporting it as if it
    had a source.
    """
    return facts.reviewed


def pregnancy_avoid(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    if not profile.pregnancy_relevant or not _reviewed(facts):
        return None
    if facts.pregnancy_flag != "AVOID":
        return None
    return _reason(
        facts,
        rule="pregnancy_avoid",
        flag="pregnancy_flag",
        value=facts.pregnancy_flag,
        severity=AVOID,
        explanation=(
            f"{facts.name} is flagged to avoid during pregnancy, and your profile "
            "says pregnancy is relevant to you."
        ),
    )


def pregnancy_caution(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    if not profile.pregnancy_relevant or not _reviewed(facts):
        return None
    if facts.pregnancy_flag != "CAUTION":
        return None
    return _reason(
        facts,
        rule="pregnancy_caution",
        flag="pregnancy_flag",
        value=facts.pregnancy_flag,
        severity=OKAY,
        explanation=(
            f"{facts.name} carries a pregnancy caution. This is not a reason to "
            "avoid the product on its own; ask a clinician about your own case."
        ),
    )


def sensitivity_avoid(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    if not _reviewed(facts):
        return None
    if facts.sensitivity_flag != "AVOID":
        return None
    return _reason(
        facts,
        rule="sensitivity_avoid",
        flag="sensitivity_flag",
        value=facts.sensitivity_flag,
        severity=AVOID,
        explanation=(
            f"{facts.name} is flagged to avoid for sensitive skin. This is a "
            "sourced statement about the ingredient, not a diagnosis about you."
        ),
    )


def sensitivity_caution(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    """A `CAUTION` flag escalates to `AVOID` only for a profile that says it reacts.

    Without the escalation, a user who has told us their skin reacts would be
    told a product is "okay" on the strength of a flag whose name is caution.
    """
    if not _reviewed(facts):
        return None
    if facts.sensitivity_flag != "CAUTION":
        return None
    severity = AVOID if profile.is_sensitive else OKAY
    explanation = (
        f"{facts.name} carries a sensitivity caution, and your profile reports "
        f"{profile.sensitivity.lower()} sensitivity."
        if profile.is_sensitive
        else f"{facts.name} carries a sensitivity caution."
    )
    return _reason(
        facts,
        rule="sensitivity_caution",
        flag="sensitivity_flag",
        value=facts.sensitivity_flag,
        severity=severity,
        explanation=explanation,
    )


def irritancy(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    if not _reviewed(facts):
        return None
    if facts.irritancy == "HIGH":
        severity = AVOID if profile.is_sensitive else OKAY
        explanation = (
            f"{facts.name} is recorded as highly irritating, and your profile "
            f"reports {profile.sensitivity.lower()} sensitivity."
            if profile.is_sensitive
            else f"{facts.name} is recorded as highly irritating."
        )
        return _reason(
            facts,
            rule="irritancy_high",
            flag="irritancy",
            value=facts.irritancy,
            severity=severity,
            explanation=explanation,
        )
    if facts.irritancy == "MODERATE" and profile.is_sensitive:
        return _reason(
            facts,
            rule="irritancy_moderate_for_sensitive_profile",
            flag="irritancy",
            value=facts.irritancy,
            severity=OKAY,
            explanation=(
                f"{facts.name} is recorded as moderately irritating, which is worth "
                "noting given the sensitivity in your profile."
            ),
        )
    return None


def comedogenicity(facts: IngredientFacts, profile: SuitabilityProfile) -> Reason | None:
    """Fires only when the profile reports a concern the flag speaks to.

    A `HIGH` comedogenicity ingredient in a product for someone with no such
    concern is not a reason to avoid it, and firing anyway would make every
    verdict noise.
    """
    if not _reviewed(facts) or not profile.has_comedogenicity_concern:
        return None
    if facts.comedogenicity not in ("MODERATE", "HIGH"):
        return None
    severity = AVOID if (facts.comedogenicity == "HIGH" and profile.is_sensitive) else OKAY
    return _reason(
        facts,
        rule="comedogenicity",
        flag="comedogenicity",
        value=facts.comedogenicity,
        severity=severity,
        explanation=(
            f"{facts.name} is recorded as {facts.comedogenicity.lower()} on the "
            "comedogenicity scale, and your profile lists a concern this speaks to."
        ),
    )


RULES: tuple[Rule, ...] = (
    pregnancy_avoid,
    pregnancy_caution,
    sensitivity_avoid,
    sensitivity_caution,
    irritancy,
    comedogenicity,
)


# --- the assessment ----------------------------------------------------------

_SEVERITY_ORDER: dict[str, int] = {GOOD: 0, OKAY: 1, AVOID: 2}

_SKIPPED_CHECKS = {
    "pregnancy": "Your profile does not say whether pregnancy is relevant, so no pregnancy check ran.",
    "sensitivity": "Your profile does not state a sensitivity level, so no sensitivity escalation ran.",
    "comedogenicity": "Your profile lists no concern that a comedogenicity flag speaks to, so that check ran on nothing.",
}

SKIPPED_CHECKS = _SKIPPED_CHECKS


def assess(
    ingredient_facts: list[IngredientFacts] | tuple[IngredientFacts, ...],
    profile: SuitabilityProfile,
) -> SuitabilityVerdict:
    """Weigh a product's ingredients against one person's self-reported profile.

    The verdict is the maximum severity any rule produced, with one override:
    **if any ingredient has no reviewed facts, the verdict cannot be `GOOD`.**
    That override is the whole point of the module. A scorer that started neutral
    and subtracted would return `GOOD` for a product whose ingredients are all
    unknown, and since the knowledge base ships empty, every product would be
    `GOOD` — including for a user with a documented sensitivity, on the strength
    of the database's silence.
    """
    reasons: list[Reason] = []
    unknown: list[str] = []
    unreviewed: list[str] = []

    for facts in ingredient_facts:
        if not facts.known:
            unknown.append(facts.name)
            continue
        if not facts.reviewed:
            unreviewed.append(facts.name)
            continue
        for rule in RULES:
            reason = rule(facts, profile)
            if reason is not None:
                reasons.append(reason)

    skipped: list[str] = []
    if profile.pregnant == "NOT_ASKED":
        skipped.append(_SKIPPED_CHECKS["pregnancy"])
    if profile.sensitivity == "UNKNOWN":
        skipped.append(_SKIPPED_CHECKS["sensitivity"])
    if not profile.has_comedogenicity_concern:
        skipped.append(_SKIPPED_CHECKS["comedogenicity"])

    notes: list[str] = []
    if not ingredient_facts:
        notes.append(
            "No ingredients were supplied, so there is nothing to assess. That is "
            "not the same as the product having no ingredients."
        )
        return SuitabilityVerdict(
            verdict=INSUFFICIENT_EVIDENCE,
            reasons=(),
            unknown_ingredients=(),
            unreviewed_ingredients=(),
            skipped_checks=tuple(skipped),
            notes=tuple(notes),
        )

    # Maximum severity across the rules that fired.
    severity = GOOD
    for reason in reasons:
        if _SEVERITY_ORDER[reason.severity] > _SEVERITY_ORDER[severity]:
            severity = reason.severity

    if unknown or unreviewed:
        # The override. `AVOID` survives it — a sourced reason to avoid a product
        # is not weakened by other ingredients being unknown — but `GOOD` and
        # `OKAY` do not: "nothing argued against it" is not evidence, and a
        # partially reviewed list is exactly where that confusion does damage.
        if severity != AVOID:
            severity = INSUFFICIENT_EVIDENCE
        if unknown:
            notes.append(
                f"{len(unknown)} ingredient(s) are not in the knowledge base, so "
                "nothing is known about them. That is not the same as them being safe."
            )
        if unreviewed:
            notes.append(
                f"{len(unreviewed)} ingredient(s) have no reviewed facts, so their "
                "flags carry no evidence."
            )

    if severity == GOOD:
        notes.append(
            "Every ingredient that mattered has reviewed facts and none argued "
            "against this product for your profile."
        )

    return SuitabilityVerdict(
        verdict=severity,
        reasons=tuple(reasons),
        unknown_ingredients=tuple(unknown),
        unreviewed_ingredients=tuple(unreviewed),
        skipped_checks=tuple(skipped),
        notes=tuple(notes),
    )
