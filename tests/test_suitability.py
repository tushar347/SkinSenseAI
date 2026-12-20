"""The suitability engine: what a verdict is allowed to claim.

The rule that makes this module honest is tested first:

**An ingredient with no reviewed facts is not an ingredient with no risk.**

A scorer that started at a neutral score and subtracted for flags would return
`GOOD` for a product whose ingredients are all unknown. Since the knowledge base
ships **empty**, that design would tell every user — including one with a
documented sensitivity — that every product suits them, on the strength of the
database's silence. So `INSUFFICIENT_EVIDENCE` is a real outcome and nothing
upgrades it into `GOOD`.

The rest follows from that:

* `AVOID` and `OKAY` both require reviewed evidence. An unreviewed ingredient can
  never produce either.
* `AVOID` survives unknown ingredients; `GOOD` and `OKAY` do not. A sourced
  reason to avoid a product is not weakened by other ingredients being unknown.
* Every reason that moved the verdict carries its source and confidence.
* A check that did not run is reported as skipped, not as clear. "Nobody asked"
  and "asked and found nothing" are different, and a response that cannot say
  which happened lets a reader assume the reassuring one.
"""

from __future__ import annotations

import pytest

from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY, VERDICTS
from ai.suitability.engine import (
    PREGNANT_VALUES,
    SENSITIVITY_VALUES,
    Reason,
    SuitabilityProfile,
    SuitabilityVerdict,
    assess,
)
from backend.app.scanner.knowledge import UNKNOWN, IngredientFacts


def _facts(name: str = "Glycerin", **overrides) -> IngredientFacts:
    """A reviewed ingredient, so each test changes only what it is about."""
    values = {
        "known": True,
        "reviewed": True,
        "source": "A reviewed reference",
        "confidence": "MEDIUM",
        "irritancy": "NONE_KNOWN",
        "comedogenicity": "NONE_KNOWN",
        "pregnancy_flag": "NO_KNOWN_CONCERN",
        "sensitivity_flag": "NO_KNOWN_CONCERN",
    }
    values.update(overrides)
    return IngredientFacts(name=name, **values)


def _unknown(name: str = "Unobtainium") -> IngredientFacts:
    return IngredientFacts(name=name, known=False, reviewed=False)


def _unreviewed(name: str = "Glycerin") -> IngredientFacts:
    return IngredientFacts(name=name, known=True, reviewed=False)


def _profile(**overrides) -> SuitabilityProfile:
    values = {"sensitivity": "NONE", "pregnant": "NO"}
    values.update(overrides)
    return SuitabilityProfile(**values)


# --- the central rule --------------------------------------------------------


def test_a_fully_reviewed_harmless_product_is_good() -> None:
    result = assess([_facts()], _profile())
    assert result.verdict == GOOD
    assert result.reasons == ()


def test_an_unknown_ingredient_cannot_produce_good() -> None:
    """The knowledge base ships empty, so this is the case every product hits
    today. A `GOOD` here would tell a user with a documented sensitivity that a
    product suits them on the strength of the database's silence."""
    result = assess([_unknown()], _profile())
    assert result.verdict == INSUFFICIENT_EVIDENCE
    assert result.verdict != GOOD


def test_an_unreviewed_ingredient_cannot_produce_good() -> None:
    """Known by name, with no source. The row exists, so a naive scorer would
    find no flags and call it clean."""
    result = assess([_unreviewed()], _profile())
    assert result.verdict == INSUFFICIENT_EVIDENCE


def test_an_unknown_ingredient_cannot_produce_okay() -> None:
    result = assess([_facts(), _unknown()], _profile())
    assert result.verdict == INSUFFICIENT_EVIDENCE
    assert result.verdict != OKAY


def test_one_unknown_ingredient_among_reviewed_ones_blocks_a_good_verdict() -> None:
    result = assess([_facts("A"), _facts("B"), _unknown("C")], _profile())
    assert result.verdict == INSUFFICIENT_EVIDENCE


def test_insufficient_evidence_names_the_ingredients_it_could_not_review() -> None:
    result = assess([_unknown("Unobtainium"), _unreviewed("Glycerin")], _profile())
    assert result.unknown_ingredients == ("Unobtainium",)
    assert result.unreviewed_ingredients == ("Glycerin",)


def test_insufficient_evidence_says_unknown_is_not_safety() -> None:
    result = assess([_unknown()], _profile())
    assert any("not the same as them being safe" in note for note in result.notes)


def test_an_empty_ingredient_list_is_insufficient_evidence_not_good() -> None:
    """No ingredients is not the same as no concerning ingredients."""
    result = assess([], _profile())
    assert result.verdict == INSUFFICIENT_EVIDENCE
    assert any("nothing to assess" in note for note in result.notes)


def test_no_rules_fire_without_reviewed_facts() -> None:
    """An unreviewed row's flags are `UNKNOWN`, and a rule must not read them as
    evidence. A rule that fired here would report a verdict with no source."""
    result = assess(
        [_unreviewed()],
        _profile(sensitivity="HIGH", pregnant="YES", concerns=("acne",)),
    )
    assert result.reasons == ()
    assert result.verdict == INSUFFICIENT_EVIDENCE


# --- AVOID survives the unknown-ingredient override --------------------------


def test_a_reviewed_reason_to_avoid_survives_unknown_ingredients() -> None:
    """A sourced reason to avoid a product is not weakened by other ingredients
    being unknown — and suppressing it would be the more dangerous failure."""
    result = assess(
        [_facts("Retinol", pregnancy_flag="AVOID"), _unknown("Unobtainium")],
        _profile(pregnant="YES"),
    )
    assert result.verdict == AVOID
    assert result.unknown_ingredients == ("Unobtainium",)


def test_a_reviewed_okay_becomes_insufficient_when_others_are_unknown() -> None:
    result = assess(
        [_facts("Retinol", pregnancy_flag="CAUTION"), _unknown("Unobtainium")],
        _profile(pregnant="YES"),
    )
    assert result.verdict == INSUFFICIENT_EVIDENCE
    assert result.reasons, "the reasons that did fire are still reported"


# --- pregnancy ---------------------------------------------------------------


def test_a_pregnancy_avoid_flag_fires_for_a_relevant_profile() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="YES"))
    assert result.verdict == AVOID
    assert result.reasons[0].rule == "pregnancy_avoid"


def test_a_pregnancy_avoid_flag_does_not_fire_when_pregnancy_is_irrelevant() -> None:
    """Telling every user to avoid a product over a pregnancy flag would be a
    false positive that trains people to ignore the verdict."""
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="NO"))
    assert result.verdict == GOOD


def test_a_pregnancy_caution_flag_is_okay_not_avoid() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="CAUTION")], _profile(pregnant="YES"))
    assert result.verdict == OKAY


def test_trying_counts_as_relevant() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="TRYING"))
    assert result.verdict == AVOID


def test_an_unasked_pregnancy_question_reports_the_check_as_skipped() -> None:
    """`NOT_ASKED` is not `NO`. The first means no rule ran, the second means a
    rule ran and found nothing, and a response that cannot tell them apart lets
    a reader assume the reassuring one."""
    result = assess([_facts()], _profile(pregnant="NOT_ASKED"))
    assert any("pregnancy" in check.lower() for check in result.skipped_checks)


def test_an_asked_pregnancy_question_does_not_report_the_check_as_skipped() -> None:
    result = assess([_facts()], _profile(pregnant="NO"))
    assert not any("pregnancy" in check.lower() for check in result.skipped_checks)


# --- sensitivity -------------------------------------------------------------


def test_a_sensitivity_avoid_flag_is_avoid_for_everyone() -> None:
    result = assess([_facts("Fragrance", sensitivity_flag="AVOID")], _profile())
    assert result.verdict == AVOID


def test_a_sensitivity_caution_is_okay_for_a_non_sensitive_profile() -> None:
    result = assess([_facts("Fragrance", sensitivity_flag="CAUTION")], _profile(sensitivity="NONE"))
    assert result.verdict == OKAY


def test_a_sensitivity_caution_escalates_to_avoid_for_a_sensitive_profile() -> None:
    """Without the escalation, a user who has told us their skin reacts would be
    told a product is "okay" on the strength of a flag named caution."""
    result = assess(
        [_facts("Fragrance", sensitivity_flag="CAUTION")], _profile(sensitivity="MODERATE")
    )
    assert result.verdict == AVOID


def test_a_low_sensitivity_profile_does_not_escalate() -> None:
    result = assess([_facts("Fragrance", sensitivity_flag="CAUTION")], _profile(sensitivity="LOW"))
    assert result.verdict == OKAY


def test_an_unstated_sensitivity_reports_the_check_as_skipped() -> None:
    result = assess([_facts()], _profile(sensitivity="UNKNOWN"))
    assert any("sensitivity" in check.lower() for check in result.skipped_checks)


# --- irritancy ---------------------------------------------------------------


def test_high_irritancy_is_okay_for_a_non_sensitive_profile() -> None:
    result = assess([_facts("Glycolic Acid", irritancy="HIGH")], _profile(sensitivity="NONE"))
    assert result.verdict == OKAY


def test_high_irritancy_is_avoid_for_a_sensitive_profile() -> None:
    result = assess([_facts("Glycolic Acid", irritancy="HIGH")], _profile(sensitivity="HIGH"))
    assert result.verdict == AVOID


def test_moderate_irritancy_is_noted_only_for_a_sensitive_profile() -> None:
    """Firing for everyone would make every verdict noise."""
    noted = assess([_facts("Glycolic Acid", irritancy="MODERATE")], _profile(sensitivity="HIGH"))
    assert noted.verdict == OKAY
    assert noted.reasons

    quiet = assess([_facts("Glycolic Acid", irritancy="MODERATE")], _profile(sensitivity="NONE"))
    assert quiet.verdict == GOOD
    assert quiet.reasons == ()


def test_low_irritancy_fires_nothing() -> None:
    result = assess([_facts("Glycerin", irritancy="LOW")], _profile(sensitivity="HIGH"))
    assert result.reasons == ()


# --- comedogenicity ----------------------------------------------------------


def test_comedogenicity_fires_only_for_a_relevant_concern() -> None:
    flagged = _facts("Coconut Oil", comedogenicity="HIGH")

    relevant = assess([flagged], _profile(concerns=("acne",)))
    assert relevant.verdict == OKAY
    assert relevant.reasons

    irrelevant = assess([flagged], _profile(concerns=("dryness",)))
    assert irrelevant.verdict == GOOD
    assert irrelevant.reasons == ()


def test_comedogenicity_is_skipped_when_no_concern_speaks_to_it() -> None:
    result = assess([_facts("Coconut Oil", comedogenicity="HIGH")], _profile(concerns=("dryness",)))
    assert any("comedogenicity" in check.lower() for check in result.skipped_checks)


def test_a_high_comedogenicity_is_avoid_for_a_sensitive_profile_with_the_concern() -> None:
    result = assess(
        [_facts("Coconut Oil", comedogenicity="HIGH")],
        _profile(concerns=("acne",), sensitivity="HIGH"),
    )
    assert result.verdict == AVOID


def test_moderate_comedogenicity_is_okay_even_for_a_sensitive_profile() -> None:
    result = assess(
        [_facts("Coconut Oil", comedogenicity="MODERATE")],
        _profile(concerns=("blackheads",), sensitivity="HIGH"),
    )
    assert result.verdict == OKAY


def test_concern_matching_is_case_insensitive() -> None:
    result = assess([_facts("Coconut Oil", comedogenicity="HIGH")], _profile(concerns=("Acne",)))
    assert result.reasons


# --- reasons -----------------------------------------------------------------


def test_every_reason_carries_its_source_and_confidence() -> None:
    """A reason that cannot name where it came from is not an explanation, it is
    an assertion, and a user cannot check an assertion."""
    result = assess(
        [_facts("Retinol", pregnancy_flag="AVOID", source="A handbook", confidence="HIGH")],
        _profile(pregnant="YES"),
    )
    assert result.reasons
    for reason in result.reasons:
        assert reason.source == "A handbook"
        assert reason.confidence == "HIGH"


def test_a_reason_names_the_ingredient_the_flag_and_the_value() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="YES"))
    reason = result.reasons[0]
    assert reason.ingredient == "Retinol"
    assert reason.flag == "pregnancy_flag"
    assert reason.value == "AVOID"


def test_a_reason_explanation_is_a_sentence_not_a_code() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="YES"))
    assert len(result.reasons[0].explanation.split()) > 5
    assert "Retinol" in result.reasons[0].explanation


def test_the_pregnancy_reason_says_it_is_not_a_diagnosis() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="YES"))
    assert "ask a clinician" in result.reasons[0].explanation.lower() or "profile" in result.reasons[0].explanation.lower()


def test_every_fired_rule_is_reported_not_just_the_worst() -> None:
    """A user should see both the pregnancy caution and the irritancy note, not
    only whichever one won."""
    result = assess(
        [
            _facts("A", pregnancy_flag="CAUTION"),
            _facts("B", irritancy="MODERATE"),
        ],
        _profile(pregnant="YES", sensitivity="HIGH"),
    )
    assert len(result.reasons) == 2
    assert {reason.rule for reason in result.reasons} == {
        "pregnancy_caution",
        "irritancy_moderate_for_sensitive_profile",
    }


def test_the_verdict_is_the_maximum_severity_not_an_average() -> None:
    """An average would let one `AVOID` be outvoted by three harmless
    ingredients."""
    result = assess(
        [
            _facts("A", pregnancy_flag="AVOID"),
            _facts("B"),
            _facts("C"),
            _facts("D"),
        ],
        _profile(pregnant="YES"),
    )
    assert result.verdict == AVOID


# --- serialisation and vocabulary -------------------------------------------


def test_the_verdict_vocabulary_is_closed_and_includes_insufficient_evidence() -> None:
    assert INSUFFICIENT_EVIDENCE in VERDICTS
    assert set(VERDICTS) == {GOOD, OKAY, AVOID, INSUFFICIENT_EVIDENCE}


def test_the_serialised_form_carries_reasons_and_skips() -> None:
    result = assess([_facts("Retinol", pregnancy_flag="AVOID")], _profile(pregnant="YES"))
    payload = result.to_dict()
    assert payload["verdict"] == AVOID
    assert payload["reasons"][0]["rule"] == "pregnancy_avoid"
    assert "skipped_checks" in payload


def test_a_good_verdict_says_why_it_is_good() -> None:
    result = assess([_facts()], _profile())
    assert any("reviewed facts" in note for note in result.notes)


def test_is_avoid_is_a_convenience_that_matches_the_verdict() -> None:
    assert assess([_facts("R", pregnancy_flag="AVOID")], _profile(pregnant="YES")).is_avoid is True
    assert assess([_facts()], _profile()).is_avoid is False


# --- the vocabularies --------------------------------------------------------


def test_the_profile_vocabularies_include_the_not_asked_states() -> None:
    """Without `NOT_ASKED` and `UNKNOWN` the engine could not tell "nobody
    asked" from "asked and clear"."""
    assert "NOT_ASKED" in PREGNANT_VALUES
    assert "UNKNOWN" in SENSITIVITY_VALUES


def test_an_empty_profile_reports_every_check_as_skipped() -> None:
    """A user with no `SkinProfile` gets all-defaults, and the response must say
    which checks had nothing to run on."""
    result = assess([_facts()], SuitabilityProfile())
    assert len(result.skipped_checks) == 3


def test_a_fully_specified_profile_reports_nothing_skipped() -> None:
    result = assess([_facts()], _profile(concerns=("acne",), sensitivity="HIGH", pregnant="YES"))
    assert result.skipped_checks == ()
