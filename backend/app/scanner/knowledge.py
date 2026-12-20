"""The ingredient knowledge base: how a fact is looked up, and what "unknown" means.

## The rule this module exists to enforce

**An ingredient with no reviewed facts is not an ingredient with no risk.**

The suitability engine (M3.7) will be asked about ingredients that appear on real
labels, and most of them will not be in this database. The tempting shortcut is
to treat a miss as a clean bill of health — the product "contains nothing
flagged", so it is fine. That is a claim, and it is false whenever the database
is smaller than the world, which it always is.

So `lookup` returns an entry for every ingredient asked about, including the ones
it does not know, and the entry says `known=False` with every flag at `UNKNOWN`.
A caller cannot read "no flags" out of it, because there are no flags — there is
a statement that nothing is known.

## What "reviewed" means

An entry is `reviewed` only when it has both a `source` and a `confidence` other
than `UNKNOWN`. Those two are checked together on purpose: a source with no
stated confidence is a citation that does not say how much weight it carries, and
a confidence with no source is an assertion about nothing. Either alone would let
an unreviewed row pass as reviewed.

## The alias table

`alias_map` folds aliases onto canonical names, using the parser's normalisation
so that a label's capitalisation and accents do not decide whether an ingredient
is known. Aliases carry their own confidence, and an alias that is only
`LOW`-confidence resolves the *name* — which is a spelling question — without
upgrading the *facts*, which are the ingredient's own.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Ingredient, IngredientAlias, IngredientRule
from backend.app.scanner.ingredients import _normalise_name

__all__ = [
    "IngredientFacts",
    "ConflictRule",
    "alias_map",
    "lookup",
    "lookup_many",
    "conflict_rules_for",
    "UNKNOWN",
    "CONFIDENCE_VALUES",
    "IRRITANCY_VALUES",
    "COMEDOGENICITY_VALUES",
    "PREGNANCY_VALUES",
    "SENSITIVITY_VALUES",
]


# The closed vocabularies, named once so a route, a test and this module cannot
# drift apart. `UNKNOWN` appears in every one of them for the same reason: the
# absence of a review is a state the system must be able to represent.
UNKNOWN = "UNKNOWN"

CONFIDENCE_VALUES: tuple[str, ...] = (UNKNOWN, "LOW", "MEDIUM", "HIGH")
IRRITANCY_VALUES: tuple[str, ...] = (UNKNOWN, "NONE_KNOWN", "LOW", "MODERATE", "HIGH")
COMEDOGENICITY_VALUES: tuple[str, ...] = (UNKNOWN, "NONE_KNOWN", "LOW", "MODERATE", "HIGH")
PREGNANCY_VALUES: tuple[str, ...] = (UNKNOWN, "NO_KNOWN_CONCERN", "CAUTION", "AVOID")
SENSITIVITY_VALUES: tuple[str, ...] = (UNKNOWN, "NO_KNOWN_CONCERN", "CAUTION", "AVOID")

_VOCABULARIES: dict[str, tuple[str, ...]] = {
    "confidence": CONFIDENCE_VALUES,
    "irritancy": IRRITANCY_VALUES,
    "comedogenicity": COMEDOGENICITY_VALUES,
    "pregnancy_flag": PREGNANCY_VALUES,
    "sensitivity_flag": SENSITIVITY_VALUES,
}


def valid_value(field_name: str, value: str) -> bool:
    """Whether a value belongs to a vocabulary. Unknown fields are rejected.

    A field this module does not know about is *not* silently accepted: a typo in
    a column name would otherwise let an arbitrary string into a column the
    suitability engine reads as a risk level.
    """
    vocabulary = _VOCABULARIES.get(field_name)
    if vocabulary is None:
        return False
    return value in vocabulary


@dataclass(frozen=True)
class IngredientFacts:
    """What is known about one ingredient, including that nothing is.

    `known` is whether the knowledge base has a row at all. `reviewed` is the
    stronger statement — a source and a stated confidence. Everything else is a
    flag whose `UNKNOWN` value means "nobody has assessed this", which is why
    these fields are strings and not booleans.
    """

    name: str
    known: bool
    reviewed: bool
    function: str | None = None
    irritancy: str = UNKNOWN
    comedogenicity: str = UNKNOWN
    pregnancy_flag: str = UNKNOWN
    sensitivity_flag: str = UNKNOWN
    source: str | None = None
    confidence: str = UNKNOWN
    usage_notes: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def has_evidence(self) -> bool:
        """Whether any flag carries a reviewed value at all.

        A caller that wants to say "we found nothing concerning" must check this
        first. Without it, `irritancy == "NONE_KNOWN"` and `irritancy ==
        "UNKNOWN"` both read as "not high", and only one of them is evidence.
        """
        return self.reviewed

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "known": self.known,
            "reviewed": self.reviewed,
            "function": self.function,
            "irritancy": self.irritancy,
            "comedogenicity": self.comedogenicity,
            "pregnancy_flag": self.pregnancy_flag,
            "sensitivity_flag": self.sensitivity_flag,
            "source": self.source,
            "confidence": self.confidence,
            "usage_notes": self.usage_notes,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ConflictRule:
    """One reviewed statement that two ingredients should not be layered.

    `rule_code` is the vocabulary the routine engine (M3.9) acts on. `confidence`
    travels with it because a conflict rule is exactly as trustworthy as its
    source, and an unsourced rule must not silently forbid a user from using two
    products they own.
    """

    ingredient_a: str
    ingredient_b: str
    rule_code: str
    notes: str | None
    source: str | None
    confidence: str

    @property
    def reviewed(self) -> bool:
        return bool(self.source) and self.confidence != UNKNOWN

    def to_dict(self) -> dict[str, object]:
        return {
            "ingredient_a": self.ingredient_a,
            "ingredient_b": self.ingredient_b,
            "rule_code": self.rule_code,
            "notes": self.notes,
            "source": self.source,
            "confidence": self.confidence,
            "reviewed": self.reviewed,
        }


def alias_map(db: Session) -> dict[str, str]:
    """Normalised alias → canonical ingredient name.

    Built from the database on each call. The table is small and this is a
    per-request read, so caching would buy nothing while adding a way for a
    stale alias to outlive an edit.
    """
    names = {
        ingredient.id: ingredient.name
        for ingredient in db.scalars(select(Ingredient)).all()
    }
    mapping: dict[str, str] = {}
    for name in names.values():
        mapping[_normalise_name(name)] = name
    for alias in db.scalars(select(IngredientAlias)).all():
        canonical = names.get(alias.ingredient_id)
        if canonical is None:
            # An alias whose ingredient is gone. Skipped rather than mapped to
            # itself: mapping it would create a second name for nothing.
            continue
        mapping[_normalise_name(alias.alias)] = canonical
    return mapping


def _facts_from_row(ingredient: Ingredient) -> IngredientFacts:
    reviewed = bool(ingredient.source) and ingredient.confidence != UNKNOWN
    notes: list[str] = []
    if not reviewed:
        # The distinction that matters most: say *why* this is unreviewed, so a
        # caller reading only the flags cannot mistake it for a clean result.
        if not ingredient.source:
            notes.append("No source is recorded for this ingredient, so its flags are unreviewed.")
        else:
            notes.append("A source is recorded but no confidence was stated, so the flags are unreviewed.")
    return IngredientFacts(
        name=ingredient.name,
        known=True,
        reviewed=reviewed,
        function=ingredient.function,
        irritancy=ingredient.irritancy,
        comedogenicity=ingredient.comedogenicity,
        pregnancy_flag=ingredient.pregnancy_flag,
        sensitivity_flag=ingredient.sensitivity_flag,
        source=ingredient.source,
        confidence=ingredient.confidence,
        usage_notes=ingredient.usage_notes,
        notes=tuple(notes),
    )


def lookup(db: Session, name: str, aliases: dict[str, str] | None = None) -> IngredientFacts:
    """Look one ingredient up by any spelling the knowledge base knows.

    Returns an `unknown(name)` entry rather than `None`. A `None` return is an
    invitation to write `if facts is None: return "fine"`, and that line is the
    bug this whole module exists to prevent.
    """
    mapping = alias_map(db) if aliases is None else aliases
    canonical = mapping.get(_normalise_name(name))
    if canonical is None:
        return IngredientFacts(
            name=name,
            known=False,
            reviewed=False,
            notes=(
                "This ingredient is not in the knowledge base, so nothing is known "
                "about it. That is not the same as it being safe.",
            ),
        )
    ingredient = db.scalar(select(Ingredient).where(Ingredient.name == canonical))
    if ingredient is None:  # pragma: no cover — the alias map and the table are read together
        return IngredientFacts(
            name=name,
            known=False,
            reviewed=False,
            notes=("This ingredient is not in the knowledge base.",),
        )
    return _facts_from_row(ingredient)


def lookup_many(
    db: Session, names: list[str] | tuple[str, ...]
) -> tuple[IngredientFacts, ...]:
    """Look up several names with one alias-map build."""
    mapping = alias_map(db)
    return tuple(lookup(db, name, aliases=mapping) for name in names)


def conflict_rules_for(db: Session, ingredient_ids: list[str] | tuple[str, ...]) -> tuple[ConflictRule, ...]:
    """Every conflict rule whose two ingredients are both in the given set.

    A rule is returned when both sides are present. A rule naming an ingredient
    the caller did not ask about is *not* returned: the caller is asking about a
    set, and a rule about an ingredient outside that set is not a conflict in it.
    """
    wanted = set(ingredient_ids)
    if len(wanted) < 2:
        return ()
    names = {
        ingredient.id: ingredient.name
        for ingredient in db.scalars(select(Ingredient)).all()
    }
    rules: list[ConflictRule] = []
    for rule in db.scalars(select(IngredientRule)).all():
        if rule.ingredient_a_id not in wanted or rule.ingredient_b_id not in wanted:
            continue
        name_a = names.get(rule.ingredient_a_id)
        name_b = names.get(rule.ingredient_b_id)
        if name_a is None or name_b is None:  # pragma: no cover — FK-enforced
            continue
        rules.append(
            ConflictRule(
                ingredient_a=name_a,
                ingredient_b=name_b,
                rule_code=rule.rule_code,
                notes=rule.notes,
                source=rule.source,
                confidence=rule.confidence,
            )
        )
    return tuple(rules)
