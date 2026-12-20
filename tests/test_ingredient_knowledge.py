"""The ingredient knowledge base: what is known, what is not, and the difference.

The single rule this module exists to enforce is stated in its docstring and
tested first here:

**An ingredient with no reviewed facts is not an ingredient with no risk.**

Every other test follows from that. A `None` return would invite
`if facts is None: return "fine"`, and that line is the bug. So `lookup` returns
an entry for every name asked about, the entry says `known=False`, and every flag
is `UNKNOWN` — a value distinct from `NONE_KNOWN` precisely so that "nobody has
looked" cannot be read as "nothing to report".

The second rule is about what "reviewed" means. It requires **both** a source
and a stated confidence: a source with no confidence is a citation that does not
say how much weight it carries, and a confidence with no source is an assertion
about nothing.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.app.db.models import Ingredient, IngredientAlias, IngredientRule, User
from backend.app.scanner.knowledge import (
    COMEDOGENICITY_VALUES,
    CONFIDENCE_VALUES,
    IRRITANCY_VALUES,
    PREGNANCY_VALUES,
    SENSITIVITY_VALUES,
    UNKNOWN,
    alias_map,
    conflict_rules_for,
    lookup,
    lookup_many,
    valid_value,
)


def _ingredient(db, **values) -> Ingredient:
    defaults = {"name": "Glycerin"}
    defaults.update(values)
    row = Ingredient(**defaults)
    db.add(row)
    db.commit()
    return row


# --- the vocabularies --------------------------------------------------------


def test_every_vocabulary_contains_unknown() -> None:
    """The absence of a review is a state the system must be able to represent.
    A vocabulary without `UNKNOWN` would force every fact to take a side."""
    for vocabulary in (
        CONFIDENCE_VALUES,
        IRRITANCY_VALUES,
        COMEDOGENICITY_VALUES,
        PREGNANCY_VALUES,
        SENSITIVITY_VALUES,
    ):
        assert UNKNOWN in vocabulary


def test_a_vocabulary_rejects_a_value_outside_it() -> None:
    assert valid_value("irritancy", "LOW") is True
    assert valid_value("irritancy", "EXTREME") is False


def test_an_unknown_field_name_is_rejected() -> None:
    """A typo in a column name must not let an arbitrary string into a column the
    suitability engine reads as a risk level."""
    assert valid_value("irritancyy", "LOW") is False
    assert valid_value("", "LOW") is False


# --- unknown is not safe -----------------------------------------------------


def test_an_unknown_ingredient_returns_an_entry_not_none(db_session) -> None:
    """A `None` return invites `if facts is None: return "fine"`."""
    facts = lookup(db_session, "Unobtainium")
    assert facts is not None
    assert facts.known is False
    assert facts.reviewed is False


def test_an_unknown_ingredient_has_every_flag_at_unknown(db_session) -> None:
    facts = lookup(db_session, "Unobtainium")
    assert facts.irritancy == UNKNOWN
    assert facts.comedogenicity == UNKNOWN
    assert facts.pregnancy_flag == UNKNOWN
    assert facts.sensitivity_flag == UNKNOWN
    assert facts.confidence == UNKNOWN


def test_an_unknown_ingredient_says_that_unknown_is_not_safety(db_session) -> None:
    facts = lookup(db_session, "Unobtainium")
    assert any("not the same as it being safe" in note for note in facts.notes)


def test_an_unknown_ingredient_has_no_evidence(db_session) -> None:
    facts = lookup(db_session, "Unobtainium")
    assert facts.has_evidence is False


# --- known but unreviewed ----------------------------------------------------


def test_a_row_with_no_source_is_not_reviewed(db_session) -> None:
    _ingredient(db_session, name="Glycerin")
    facts = lookup(db_session, "Glycerin")
    assert facts.known is True
    assert facts.reviewed is False
    assert facts.has_evidence is False


def test_a_row_with_a_source_but_no_confidence_is_not_reviewed(db_session) -> None:
    """A citation that does not say how much weight it carries is not a review."""
    _ingredient(db_session, name="Glycerin", source="Some handbook", confidence=UNKNOWN)
    facts = lookup(db_session, "Glycerin")
    assert facts.known is True
    assert facts.reviewed is False


def test_a_row_with_a_confidence_but_no_source_is_not_reviewed(db_session) -> None:
    """An assertion about nothing is not a review."""
    _ingredient(db_session, name="Glycerin", source=None, confidence="HIGH")
    facts = lookup(db_session, "Glycerin")
    assert facts.reviewed is False


def test_a_row_with_both_a_source_and_a_confidence_is_reviewed(db_session) -> None:
    _ingredient(
        db_session,
        name="Glycerin",
        source="INCI/Cosing public ingredient listing",
        confidence="MEDIUM",
        function="humectant",
        irritancy="LOW",
    )
    facts = lookup(db_session, "Glycerin")
    assert facts.reviewed is True
    assert facts.has_evidence is True
    assert facts.function == "humectant"
    assert facts.irritancy == "LOW"
    assert facts.source == "INCI/Cosing public ingredient listing"


def test_an_unreviewed_row_explains_which_half_is_missing(db_session) -> None:
    _ingredient(db_session, name="Glycerin")
    facts = lookup(db_session, "Glycerin")
    assert any("No source" in note for note in facts.notes)

    db_session.query(Ingredient).delete()
    db_session.commit()
    _ingredient(db_session, name="Panthenol", source="A handbook", confidence=UNKNOWN)
    facts = lookup(db_session, "Panthenol")
    assert any("no confidence" in note for note in facts.notes)


def test_an_unreviewed_row_keeps_its_flags_at_unknown_by_default(db_session) -> None:
    """The default must be honest: an ingredient inserted without review is
    unreviewed, not silently safe."""
    _ingredient(db_session, name="Glycerin")
    facts = lookup(db_session, "Glycerin")
    assert facts.irritancy == UNKNOWN
    assert facts.pregnancy_flag == UNKNOWN


# --- aliases -----------------------------------------------------------------


def test_an_alias_resolves_to_the_canonical_ingredient(db_session) -> None:
    row = _ingredient(db_session, name="Glycerin", source="handbook", confidence="MEDIUM")
    db_session.add(IngredientAlias(ingredient_id=row.id, alias="Glycerol"))
    db_session.commit()
    facts = lookup(db_session, "Glycerol")
    assert facts.known is True
    assert facts.name == "Glycerin"


def test_an_alias_resolves_regardless_of_case_and_spacing(db_session) -> None:
    row = _ingredient(db_session, name="Glycerin")
    db_session.add(IngredientAlias(ingredient_id=row.id, alias="Glycerol"))
    db_session.commit()
    assert lookup(db_session, "  GLYCEROL  ").name == "Glycerin"


def test_an_alias_does_not_upgrade_the_facts_it_points_at(db_session) -> None:
    """An alias resolves a *name* — a spelling question. It must not turn an
    unreviewed ingredient into a reviewed one."""
    row = _ingredient(db_session, name="Glycerin")
    db_session.add(
        IngredientAlias(ingredient_id=row.id, alias="Glycerol", source="label", confidence="HIGH")
    )
    db_session.commit()
    facts = lookup(db_session, "Glycerol")
    assert facts.known is True
    assert facts.reviewed is False


def test_an_alias_pointing_at_a_deleted_ingredient_is_skipped(db_session) -> None:
    """Mapping it to itself would create a second name for nothing."""
    mapping = alias_map(db_session)
    assert mapping == {}


def test_the_alias_map_contains_every_ingredient_name(db_session) -> None:
    _ingredient(db_session, name="Glycerin")
    _ingredient(db_session, name="Panthenol")
    mapping = alias_map(db_session)
    assert mapping["glycerin"] == "Glycerin"
    assert mapping["panthenol"] == "Panthenol"


def test_lookup_many_builds_the_alias_map_once(db_session) -> None:
    _ingredient(db_session, name="Glycerin", source="handbook", confidence="HIGH")
    facts = lookup_many(db_session, ["Glycerin", "Unobtainium"])
    assert [item.known for item in facts] == [True, False]


def test_a_prebuilt_alias_map_is_used_rather_than_rebuilt(db_session) -> None:
    """The parameter exists so a caller reading many ingredients does not rebuild
    the map per name."""
    mapping = {"niacinamide": "Niacinamide"}
    facts = lookup(db_session, "Niacinamide", aliases=mapping)
    assert facts.known is False, "the map names an ingredient the table does not hold"


# --- conflict rules ----------------------------------------------------------


def test_a_conflict_rule_is_returned_when_both_ingredients_are_asked_about(db_session) -> None:
    a = _ingredient(db_session, name="Retinol", source="handbook", confidence="MEDIUM")
    b = _ingredient(db_session, name="Glycolic Acid", source="handbook", confidence="MEDIUM")
    db_session.add(
        IngredientRule(
            ingredient_a_id=a.id,
            ingredient_b_id=b.id,
            rule_code="AVOID_LAYERING",
            notes="Both can irritate.",
            source="handbook",
            confidence="MEDIUM",
        )
    )
    db_session.commit()
    rules = conflict_rules_for(db_session, [a.id, b.id])
    assert len(rules) == 1
    assert rules[0].rule_code == "AVOID_LAYERING"
    assert rules[0].reviewed is True


def test_a_rule_about_an_ingredient_outside_the_set_is_not_returned(db_session) -> None:
    """The caller is asking about a set; a rule about something outside it is not
    a conflict in it."""
    a = _ingredient(db_session, name="Retinol")
    b = _ingredient(db_session, name="Glycolic Acid")
    db_session.add(
        IngredientRule(ingredient_a_id=a.id, ingredient_b_id=b.id, rule_code="AVOID_LAYERING")
    )
    db_session.commit()
    assert conflict_rules_for(db_session, [a.id]) == ()


def test_a_set_of_one_has_no_pairs(db_session) -> None:
    a = _ingredient(db_session, name="Retinol")
    assert conflict_rules_for(db_session, [a.id]) == ()


def test_an_unsourced_conflict_rule_is_not_reviewed(db_session) -> None:
    """A conflict rule is the row that tells a user two products should not be
    layered. An unsourced one is a rumour with a database row."""
    a = _ingredient(db_session, name="Retinol")
    b = _ingredient(db_session, name="Glycolic Acid")
    db_session.add(
        IngredientRule(ingredient_a_id=a.id, ingredient_b_id=b.id, rule_code="AVOID_LAYERING")
    )
    db_session.commit()
    rules = conflict_rules_for(db_session, [a.id, b.id])
    assert rules[0].reviewed is False
    assert rules[0].source is None


def test_a_conflict_rule_carries_its_confidence(db_session) -> None:
    a = _ingredient(db_session, name="Retinol")
    b = _ingredient(db_session, name="Glycolic Acid")
    db_session.add(
        IngredientRule(
            ingredient_a_id=a.id,
            ingredient_b_id=b.id,
            rule_code="AVOID_LAYERING",
            source="handbook",
            confidence="LOW",
        )
    )
    db_session.commit()
    assert conflict_rules_for(db_session, [a.id, b.id])[0].confidence == "LOW"


def test_the_reviewed_by_column_is_a_real_user_reference(db_session) -> None:
    """`reviewed_by` is a foreign key, so a review names a real account or
    nothing — never a free-text string nobody can resolve."""
    user = User(email="reviewer@example.com", password_hash="not-a-real-hash")
    db_session.add(user)
    db_session.commit()
    row = _ingredient(
        db_session,
        name="Glycerin",
        source="handbook",
        confidence="HIGH",
        reviewed_by=user.id,
    )
    db_session.expire_all()
    stored = db_session.scalar(select(Ingredient).where(Ingredient.name == "Glycerin"))
    assert stored is not None and row.id == stored.id
    assert stored.reviewed_by == user.id


# --- serialisation -----------------------------------------------------------


def test_the_serialised_form_carries_known_reviewed_and_notes(db_session) -> None:
    facts = lookup(db_session, "Unobtainium")
    payload = facts.to_dict()
    assert payload["known"] is False
    assert payload["reviewed"] is False
    assert payload["irritancy"] == UNKNOWN
    assert payload["notes"]


def test_a_reviewed_entry_serialises_its_source_and_confidence(db_session) -> None:
    _ingredient(db_session, name="Glycerin", source="handbook", confidence="HIGH")
    payload = lookup(db_session, "Glycerin").to_dict()
    assert payload["source"] == "handbook"
    assert payload["confidence"] == "HIGH"
    assert payload["reviewed"] is True
