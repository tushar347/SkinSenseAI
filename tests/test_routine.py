"""The routine rules: what gets placed, in what order, and what must not be layered.

The properties below are the ones whose violation would mislead a user, not the
ones that are merely tidy. The central one is first: **a product whose verdict is
`INSUFFICIENT_EVIDENCE` is not placed**, because the knowledge base ships empty
and a routine that filled itself from the database's silence would tell every
user their routine is fine while having checked nothing.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from ai.routine import ROUTINE_ROLES
from ai.routine.engine import (
    CONFLICT_RULE_CODES,
    LAYER_ORDER,
    MINIMAL_ROUTINE_ROLES,
    PERIOD_ROLES,
    REASON_CODES,
    WEEKDAYS,
    WEEKLY_ROLES,
    ConflictFinding,
    MissingSignal,
    RoutineProduct,
    RoutineProfile,
    build_routine,
)
from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY
from backend.app.scanner.knowledge import ConflictRule


def _product(
    name: str,
    role: str | None = "CLEANSER",
    verdict: str = GOOD,
    ingredients: tuple[str, ...] = (),
    expiry: str | None = None,
) -> RoutineProduct:
    return RoutineProduct(
        product_id=f"id-{name}",
        name=name,
        routine_role=role,
        verdict=verdict,
        ingredient_names=ingredients,
        expiry=expiry,
    )


def _rule(
    a: str,
    b: str,
    *,
    code: str = "AVOID_LAYERING",
    source: str | None = "A reviewed reference",
    confidence: str = "MEDIUM",
) -> ConflictRule:
    return ConflictRule(
        ingredient_a=a,
        ingredient_b=b,
        rule_code=code,
        notes="test rule",
        source=source,
        confidence=confidence,
    )


# --- the central rule --------------------------------------------------------


def test_a_product_with_insufficient_evidence_is_never_placed() -> None:
    """The knowledge base ships empty, so this is the normal case, not an edge one.

    A routine that placed a product on the strength of "nothing argued against it"
    would produce a confident-looking plan for every user while checking nothing.
    """
    result = build_routine([_product("Mystery Gel", verdict=INSUFFICIENT_EVIDENCE)])

    assert result.morning == ()
    assert result.evening == ()
    assert [item.reason_code for item in result.unplaced_products] == ["INSUFFICIENT_EVIDENCE"]


def test_an_avoid_verdict_is_never_placed() -> None:
    result = build_routine([_product("Bad Gel", verdict=AVOID)])

    assert result.morning == ()
    assert result.evening == ()
    assert result.unplaced_products[0].reason_code == "AVOID_VERDICT"


def test_an_okay_verdict_is_placed() -> None:
    """`OKAY` means something warrants attention, not that it is unusable.

    Refusing to place it would make `OKAY` and `AVOID` identical in the routine,
    which would throw away the distinction M3.7 draws.
    """
    result = build_routine([_product("Fine Gel", verdict=OKAY)])

    assert len(result.morning) == 1
    assert result.unplaced_products == ()


def test_an_unrecognised_verdict_is_not_placed_and_says_so() -> None:
    result = build_routine([_product("Odd Gel", verdict="PROBABLY_FINE")])

    assert result.morning == ()
    assert result.unplaced_products[0].reason_code == "UNRECOGNISED_VERDICT"


def test_an_empty_routine_says_nothing_was_judged() -> None:
    """A user shown an empty routine must not read it as a verdict on their products."""
    result = build_routine([_product("Mystery Gel", verdict=INSUFFICIENT_EVIDENCE)])

    assert any(
        "is a judgement that your products are unsuitable" in note for note in result.notes
    )
    assert any("knowledge base could not support a placement" in note for note in result.notes)


# --- roles -------------------------------------------------------------------


def test_a_product_with_no_role_is_not_placed() -> None:
    result = build_routine([_product("Roleless Gel", role=None)])

    assert result.unplaced_products[0].reason_code == "NO_ROLE_RECORDED"


def test_an_unrecognised_role_is_not_guessed_at() -> None:
    result = build_routine([_product("Weird Gel", role="MOOD_ENHANCER")])

    assert result.unplaced_products[0].reason_code == "UNRECOGNISED_ROLE"


def test_every_declared_role_has_a_layer_position() -> None:
    """`ROUTINE_ROLES` and `LAYER_ORDER` must not drift apart.

    A role declared in one and missing from the other would be silently
    unplaceable, and the only symptom would be a product the user owns never
    appearing.
    """
    assert set(ROUTINE_ROLES) == set(LAYER_ORDER)


def test_every_layer_position_is_unique() -> None:
    """Two roles sharing a position would make the order ambiguous."""
    positions = list(LAYER_ORDER.values())
    assert len(positions) == len(set(positions))


def test_sun_protection_is_morning_only() -> None:
    """Sunscreen in the evening would be a step with no purpose."""
    assert "SUN_PROTECTION" in PERIOD_ROLES["MORNING"]
    assert "SUN_PROTECTION" not in PERIOD_ROLES["EVENING"]


def test_an_exfoliant_is_evening_only() -> None:
    assert "EXFOLIANT" in PERIOD_ROLES["EVENING"]
    assert "EXFOLIANT" not in PERIOD_ROLES["MORNING"]


def test_every_role_is_reachable_and_no_role_is_orphaned() -> None:
    """A role declared in `LAYER_ORDER` but absent from both periods would be
    silently unplaceable, and the only symptom would be a product the user owns
    never appearing in their routine."""
    both = PERIOD_ROLES["MORNING"] | PERIOD_ROLES["EVENING"]
    assert set(LAYER_ORDER) <= both
    assert both <= set(LAYER_ORDER), f"periods name roles the engine does not know: {both - set(LAYER_ORDER)}"


def test_every_weekly_role_names_real_weekdays() -> None:
    for role, days in WEEKLY_ROLES.items():
        assert role in LAYER_ORDER
        assert days
        assert set(days) <= set(WEEKDAYS)


# --- ordering ----------------------------------------------------------------


def test_steps_come_back_in_layer_order() -> None:
    result = build_routine(
        [
            _product("Sunscreen", role="SUN_PROTECTION"),
            _product("Cleanser", role="CLEANSER"),
            _product("Moisturiser", role="MOISTURIZER"),
        ]
    )

    assert [step.role for step in result.morning] == ["CLEANSER", "MOISTURIZER", "SUN_PROTECTION"]


def test_the_order_is_the_same_whatever_order_the_products_arrive_in() -> None:
    """A routine that reordered itself by input order would be a different routine
    on a different day for no stated reason."""
    products = [
        _product("Sunscreen", role="SUN_PROTECTION"),
        _product("Cleanser", role="CLEANSER"),
        _product("Serum", role="SERUM"),
    ]
    forwards = build_routine(products)
    backwards = build_routine(list(reversed(products)))

    assert [s.product_id for s in forwards.morning] == [s.product_id for s in backwards.morning]


def test_two_products_with_the_same_role_are_tie_broken_by_name_not_by_score() -> None:
    result = build_routine(
        [
            _product("Beta Cleanser", role="CLEANSER"),
            _product("Alpha Cleanser", role="CLEANSER"),
        ]
    )

    assert [step.product_name for step in result.morning] == ["Alpha Cleanser", "Beta Cleanser"]


def test_the_explanation_says_the_position_comes_from_the_role() -> None:
    """A reader who is not told where the order came from will assume it is a judgement."""
    result = build_routine([_product("Cleanser", role="CLEANSER")])

    assert "from the role, not from this product" in result.morning[0].explanation


# --- weekly scheduling -------------------------------------------------------


def test_a_daily_role_has_no_weekdays() -> None:
    result = build_routine([_product("Cleanser", role="CLEANSER")])

    assert result.morning[0].weekdays == ()
    assert result.morning[0].is_daily


def test_a_weekly_role_is_scheduled_on_stated_weekdays() -> None:
    result = build_routine([_product("Polish", role="EXFOLIANT")])

    assert result.evening[0].weekdays == WEEKLY_ROLES["EXFOLIANT"]
    assert not result.evening[0].is_daily


def test_no_step_carries_a_frequency_number() -> None:
    """A per-user frequency would be a number tuned without data.

    `PlacedStep` has `weekdays` and no `frequency`, `times_per_week` or
    `percentage` — asserted structurally rather than by reading a serialised
    form, so a future field cannot slip in unnoticed.
    """
    for field in RoutineProduct.__dataclass_fields__:
        assert field not in {"frequency", "times_per_week", "score", "rank", "rating"}

    result = build_routine([_product("Polish", role="EXFOLIANT")])
    serialised = result.evening[0].to_dict()
    for forbidden in ("frequency", "times_per_week", "score", "rank", "rating", "percent"):
        assert forbidden not in serialised


# --- conflicts ---------------------------------------------------------------


def test_a_reviewed_conflict_blocks_the_later_product() -> None:
    """`CLEANSER` (layer 10) sorts before `SERUM` (layer 50), so the serum is held
    back. Both roles occupy both periods, so it is held back from both — one
    entry per period, which is what tells a reader *when* the pairing was a
    problem rather than making the product look unusable."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert [step.product_name for step in result.morning] == ["Cleanser"]
    assert [step.product_name for step in result.evening] == ["Cleanser"]
    blocked = [item for item in result.unplaced_products if item.reason_code == "REVIEWED_CONFLICT"]
    assert len(blocked) == 2
    assert {item.product_name for item in blocked} == {"Serum"}


def test_the_blocked_product_keeps_its_explanation_and_the_rule() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    blocked = next(
        item for item in result.unplaced_products if item.reason_code == "REVIEWED_CONFLICT"
    )
    assert blocked.conflict is not None
    assert blocked.conflict.source == "A reviewed reference"
    assert blocked.conflict.confidence == "MEDIUM"
    assert blocked.conflict.reviewed
    assert blocked.conflict.enforced


def test_an_unsourced_rule_enforces_nothing() -> None:
    """An unsourced conflict rule must never stop a user layering two products they own.

    `conflict_rules_for` already requires a source and a stated confidence before
    a rule counts as reviewed; this asserts the engine checks again rather than
    trusting the caller to have filtered.
    """
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha", source=None),),
    )

    assert len(result.morning) == 2
    assert result.enforced_conflicts == ()
    assert len(result.unreviewed_conflicts) == 1


def test_a_rule_with_no_stated_confidence_enforces_nothing() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha", confidence="UNKNOWN"),),
    )

    assert len(result.morning) == 2
    assert result.enforced_conflicts == ()


def test_an_unreviewed_rule_is_reported_rather_than_hidden() -> None:
    """Hiding it would conceal a known gap; enforcing it would act on a rumour."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha", source=None),),
    )

    assert len(result.unreviewed_conflicts) == 1
    assert result.unreviewed_conflicts[0].reviewed is False
    assert any("no source or no stated confidence" in note for note in result.notes)


def test_an_unrecognised_rule_code_enforces_nothing_even_when_reviewed() -> None:
    """`reviewed` says the statement has a source, not that this engine knows what
    it means. An unrecognised code is not a code that happens to be harmless."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha", code="MAYBE_SOMETHING"),),
    )

    assert len(result.morning) == 2
    assert result.enforced_conflicts == ()
    assert len(result.unreviewed_conflicts) == 1


def test_a_no_conflict_rule_does_not_block_anything() -> None:
    """The seeded demonstration rule says the pair is compatible, not that it is not."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("glycerin",)),
            _product("Serum", role="SERUM", ingredients=("panthenol",)),
        ],
        conflict_rules=(_rule("glycerin", "panthenol", code="NO_CONFLICT"),),
    )

    assert len(result.morning) == 2
    assert result.enforced_conflicts == ()


def test_a_rule_is_matched_in_either_direction() -> None:
    """A rule naming `a` and `b` means the same pairing as one naming `b` and `a`."""
    forwards = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )
    backwards = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("aha", "retinol"),),
    )

    assert len(forwards.enforced_conflicts) == len(backwards.enforced_conflicts) == 1


def test_a_rule_needs_one_ingredient_in_each_product() -> None:
    """Both sides in the same product is not a conflict between two products."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol", "aha")),
            _product("Serum", role="SERUM", ingredients=("glycerin",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert result.enforced_conflicts == ()
    assert len(result.morning) == 2


def test_ingredient_matching_ignores_case() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("Retinol",)),
            _product("Serum", role="SERUM", ingredients=("AHA",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert len(result.enforced_conflicts) == 1


def test_a_conflict_only_blocks_the_periods_where_both_products_appear() -> None:
    """A conflict makes a *pairing* unusable, and a pairing only exists where both
    products appear.

    `EXFOLIANT` (layer 30) sorts before `SERUM` (layer 50), so the serum is the
    later product and is the one held back — but only from the evening, which is
    the only period where both appear. An earlier version of the engine keyed the
    block on the product alone and would have removed the serum's morning step too,
    for a pairing that never occurs in the morning.
    """
    result = build_routine(
        [
            _product("Serum", role="SERUM", ingredients=("retinol",)),
            _product("Polish", role="EXFOLIANT", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert [step.product_name for step in result.morning] == ["Serum"]
    assert [step.product_name for step in result.evening] == ["Polish"]
    held = [item for item in result.unplaced_products if item.reason_code == "REVIEWED_CONFLICT"]
    assert len(held) == 1
    assert held[0].product_name == "Serum"
    assert "evening" in held[0].explanation


def test_a_conflict_between_two_morning_products_blocks_only_the_morning() -> None:
    """The mirror of the test above: where both appear, the later one is held back,
    and the period where only one appears is untouched.

    `SERUM` (layer 50) is earlier than `SUN_PROTECTION` (layer 80), so the
    sunscreen is held back from the morning — the only period it occupies.
    """
    result = build_routine(
        [
            _product("Serum", role="SERUM", ingredients=("retinol",)),
            _product("Sunscreen", role="SUN_PROTECTION", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert [step.product_name for step in result.morning] == ["Serum"]
    assert [step.product_name for step in result.evening] == ["Serum"]
    held = [item for item in result.unplaced_products if item.reason_code == "REVIEWED_CONFLICT"]
    assert [item.product_name for item in held] == ["Sunscreen"]


def test_a_product_blocked_from_every_period_does_not_supply_its_role() -> None:
    """A routine whose sunscreen was held back from the only period it occupies
    must say it has no sunscreen."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Sunscreen", role="SUN_PROTECTION", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert "SUN_PROTECTION" in result.missing_roles


def test_a_conflict_does_not_remove_either_product_from_the_routine() -> None:
    """The pairing is unusable, not the products.

    Removing both would tell a user to throw away two products they own because
    of what they might be layered with.
    """
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    placed = {step.product_name for step in result.morning + result.evening}
    assert placed == {"Cleanser"}


def test_a_product_blocked_by_a_conflict_is_reported_with_a_reason_code() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Serum", role="SERUM", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert all(item.reason_code in REASON_CODES for item in result.unplaced_products)


# --- expiry ------------------------------------------------------------------


def test_an_expired_product_is_not_placed() -> None:
    result = build_routine(
        [_product("Old Gel", expiry="2020-01-01")], as_of="2026-12-20"
    )

    assert result.unplaced_products[0].reason_code == "EXPIRED_PRODUCT"


def test_a_product_expiring_today_is_still_placed() -> None:
    """An expiry date is the last day it is good, not the first day it is not."""
    result = build_routine([_product("Today Gel", expiry="2026-12-20")], as_of="2026-12-20")

    assert len(result.morning) == 1


def test_no_date_means_no_expiry_check() -> None:
    """An unknown date is not a reason to call a product expired."""
    result = build_routine([_product("Old Gel", expiry="2020-01-01")], as_of=None)

    assert len(result.morning) == 1


def test_a_product_with_no_expiry_is_never_expired() -> None:
    result = build_routine([_product("Fresh Gel", expiry=None)], as_of="2026-12-20")

    assert len(result.morning) == 1


# --- missing roles -----------------------------------------------------------


def test_a_routine_with_no_sunscreen_reports_the_gap() -> None:
    result = build_routine([_product("Cleanser", role="CLEANSER")])

    assert "SUN_PROTECTION" in result.missing_roles
    assert "MOISTURIZER" in result.missing_roles


def test_the_missing_role_note_is_not_a_recommendation_to_buy() -> None:
    """`missing_roles` says what this routine lacks; it must not become a sales pitch."""
    result = build_routine([_product("Cleanser", role="CLEANSER")])

    assert any("not a recommendation to buy" in note for note in result.notes)


def test_a_complete_routine_reports_no_missing_roles() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER"),
            _product("Moisturiser", role="MOISTURIZER"),
            _product("Sunscreen", role="SUN_PROTECTION"),
        ]
    )

    assert result.missing_roles == ()


def test_every_minimal_role_is_a_role_the_engine_knows() -> None:
    assert set(MINIMAL_ROUTINE_ROLES) <= set(LAYER_ORDER)


def test_a_blocked_product_does_not_count_as_present() -> None:
    """A sunscreen held back by a conflict is not a sunscreen the routine has."""
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER", ingredients=("retinol",)),
            _product("Sunscreen", role="SUN_PROTECTION", ingredients=("aha",)),
        ],
        conflict_rules=(_rule("retinol", "aha"),),
    )

    assert "SUN_PROTECTION" in result.missing_roles


# --- the profile and the missing signals ------------------------------------


def test_the_profile_changes_nothing_today() -> None:
    """A profile field that keyed a step would be a personalisation this package
    has no evidence to make; this pins that it does not."""
    plain = build_routine([_product("Cleanser", role="CLEANSER")])
    with_profile = build_routine(
        [_product("Cleanser", role="CLEANSER")], RoutineProfile(skin_type="OILY")
    )

    assert plain.to_dict() == with_profile.to_dict()


def test_missing_signals_are_carried_through_untouched() -> None:
    signals = (MissingSignal(signal="feedback_adaptation", reason="no table"),)
    result = build_routine([_product("Cleanser")], missing_signals=signals)

    assert result.missing_signals == signals


def test_the_serialised_result_carries_no_score_anywhere() -> None:
    result = build_routine(
        [
            _product("Cleanser", role="CLEANSER"),
            _product("Sunscreen", role="SUN_PROTECTION"),
        ]
    )

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in {"score", "rank", "rating", "percent", "weight"}
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(result.to_dict())


# --- structural absences ----------------------------------------------------


def _package_sources() -> list[pathlib.Path]:
    return sorted(pathlib.Path("ai/routine").glob("*.py"))


def test_the_engine_never_calls_a_model_and_reads_no_photograph() -> None:
    """The engine is a function of products and rules. A model here would be a
    guess about somebody's skin inside a plan for what they put on it."""
    forbidden_imports = {"torch", "onnxruntime", "tensorflow", "PIL", "cv2", "numpy"}

    for path in _package_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_imports, path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_imports, path


def test_the_engine_never_reads_a_clock() -> None:
    """A date-stamped routine would tell a user something different depending on
    when they asked, which makes the output untestable and the reason invisible."""
    forbidden = {"datetime", "date", "time", "calendar"}

    for path in _package_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, path


def test_the_engine_never_opens_a_session() -> None:
    """The service owns the database. An engine that took a session could read a
    listing, and a listing could then influence the order — the M3.8 rule."""
    for path in [pathlib.Path("ai/routine/engine.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("sqlalchemy"), path
                assert not node.module.startswith("backend.app.db"), path


def test_the_engine_declares_no_numeric_ordering_key() -> None:
    """Every sort key must resolve to layer position, name or id.

    A score inside the sort would rank products, and the whole design of M3.8 and
    this package is that no quality signal exists to rank by. The check is on what
    the key *function* reads, not on whether it is inline: `_order_key` is a named
    function and is the right place for a structural order to live, so an
    assertion that every key is a lambda would forbid the readable form while
    permitting the dangerous one.
    """
    tree = ast.parse(pathlib.Path("ai/routine/engine.py").read_text(encoding="utf-8"))

    key_functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    order_key = key_functions["_order_key"]
    returned = [
        node.value
        for node in ast.walk(order_key)
        if isinstance(node, ast.Return) and node.value is not None
    ]
    assert returned, "expected _order_key to return something"

    # `routine_role` is allowed because it is the *input* to `LAYER_ORDER` — the
    # role is what decides the position, and a key that read the role and then
    # looked it up in the constant table is structural, not a ranking.
    allowed = {
        "LAYER_ORDER",
        "_role_key",
        "product",
        "name",
        "casefold",
        "product_id",
        "routine_role",
    }
    for value in returned:
        for node in ast.walk(value):
            if isinstance(node, ast.Name):
                assert node.id in allowed, f"_order_key reads {node.id!r}"
            elif isinstance(node, ast.Attribute):
                assert node.attr in allowed, f"_order_key reads .{node.attr}"

    # And no sort anywhere in the package may use a key that is neither a lambda
    # nor a declared structural helper.
    for call in [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "sorted"
    ]:
        for keyword in call.keywords:
            if keyword.arg != "key":
                continue
            assert isinstance(keyword.value, (ast.Lambda, ast.Name)), keyword.value
            if isinstance(keyword.value, ast.Name):
                assert keyword.value.id in {"_order_key"}


def test_the_conflict_rule_codes_are_all_layering_statements() -> None:
    """Every enforced code must mean "do not layer these". A code that meant
    something else and happened to be in the set would block a safe pairing."""
    for code in CONFLICT_RULE_CODES:
        assert "CONFLICT" in code or "LAYER" in code or "SEPARATE" in code


def test_an_unplaced_product_always_carries_a_reason_code() -> None:
    """An absence the user cannot interrogate is the failure this package exists
    to prevent, so every entry must carry a code from the declared vocabulary."""
    result = build_routine(
        [
            _product("Roleless", role=None),
            _product("Weird", role="MYSTERY"),
            _product("Avoided", verdict=AVOID),
            _product("Unknown", verdict=INSUFFICIENT_EVIDENCE),
        ]
    )

    assert len(result.unplaced_products) == 4
    for item in result.unplaced_products:
        assert item.reason_code in REASON_CODES
        assert item.explanation


def test_a_conflict_finding_serialises_its_source_and_confidence() -> None:
    """A finding a user cannot check is an assertion."""
    finding = ConflictFinding(
        ingredient_a="retinol",
        ingredient_b="aha",
        rule_code="AVOID_LAYERING",
        notes=None,
        source="A reviewed reference",
        confidence="MEDIUM",
        product_a="id-a",
        product_b="id-b",
        reviewed=True,
        enforced=True,
    )

    serialised = finding.to_dict()
    assert serialised["source"] == "A reviewed reference"
    assert serialised["confidence"] == "MEDIUM"
    assert serialised["reviewed"] is True
    assert serialised["enforced"] is True


@pytest.mark.parametrize("role", sorted(LAYER_ORDER))
def test_every_role_can_be_placed_somewhere(role: str) -> None:
    """A declared role with no period would be silently unplaceable."""
    result = build_routine([_product(f"{role} product", role=role)])

    placed = len(result.morning) + len(result.evening)
    assert placed >= 1, f"{role} could not be placed in either period"
