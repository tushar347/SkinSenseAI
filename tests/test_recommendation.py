"""The recommendation engine: what a list is allowed to claim.

The rule that makes this module honest is tested first:

**A product the suitability engine could not assess is not a recommendation.**

The knowledge base ships empty, so every product's verdict is
`INSUFFICIENT_EVIDENCE` today. A ranker that treated an unassessed product as a
neutral candidate would return the whole catalog as recommendations, and a list
reads as an endorsement in a way a single verdict does not. So unassessed
products are listed in their own bucket, with the reason attached, and nothing
upgrades them.

The rest follows:

* Only a `GOOD` verdict can enter `recommendations`.
* The order is structural, never a quality ranking — there is no rating in this
  system to rank by.
* A budget that was not stated is not a budget that was satisfied.
* The diversity cap is a limit on the list, and says so, rather than a judgement
  about a product.
* The response carries no score, rating, rank or percent.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from ai.recommendation import (
    ALREADY_OWNED,
    AVOID_VERDICT,
    BUDGET_CEILINGS,
    DIVERSITY_CAP,
    MAX_LIMIT,
    MAX_PER_BRAND,
    MAX_PER_ROLE,
    NO_INGREDIENTS_RECORDED,
    OKAY_VERDICT,
    OVER_BUDGET,
    PRICE_NOT_RECORDED,
    PRICE_NOT_USABLE,
    UNRECOGNISED_VERDICT,
    UNREVIEWED_INGREDIENTS,
    Candidate,
    MissingSignal,
    OwnedProduct,
    RecommendationProfile,
    recommend,
)
from ai.suitability import AVOID, GOOD, INSUFFICIENT_EVIDENCE, OKAY
from ai.suitability.engine import Reason


def _candidate(name: str = "Product", **overrides) -> Candidate:
    values = {
        "product_id": f"id-{name}",
        "name": name,
        "brand": "Brand",
        "category": "Cleanser",
        "routine_role": "CLEANSER",
        "price": 500.0,
        "ingredients": ("Glycerin",),
        "verdict": GOOD,
        "reasons": (),
        "notes": (),
    }
    values.update(overrides)
    return Candidate(**values)


def _profile(**overrides) -> RecommendationProfile:
    values = {"budget_range": None, "owned": ()}
    values.update(overrides)
    return RecommendationProfile(**values)


# --- the central rule --------------------------------------------------------


def test_an_unassessed_product_is_not_a_recommendation() -> None:
    """The knowledge base ships empty, so this is every product today."""
    result = recommend([_candidate(verdict=INSUFFICIENT_EVIDENCE)], _profile())
    assert result.recommendations == ()
    assert len(result.unassessed_products) == 1
    assert result.unassessed_products[0].reason_code == UNREVIEWED_INGREDIENTS


def test_an_unassessed_product_is_not_shown_as_not_recommended_either() -> None:
    """Neither bucket. Nothing argued against it — we simply do not know."""
    result = recommend([_candidate(verdict=INSUFFICIENT_EVIDENCE)], _profile())
    assert result.not_recommended == ()


def test_a_good_verdict_is_the_only_way_into_recommendations() -> None:
    result = recommend(
        [
            _candidate("A", verdict=GOOD),
            _candidate("B", verdict=OKAY),
            _candidate("C", verdict=AVOID),
            _candidate("D", verdict=INSUFFICIENT_EVIDENCE),
        ],
        _profile(),
    )
    assert [item.name for item in result.recommendations] == ["A"]
    assert {item.name for item in result.not_recommended} == {"B", "C"}
    assert [item.name for item in result.unassessed_products] == ["D"]


def test_a_product_with_no_recorded_ingredients_is_unassessed() -> None:
    """An empty ingredient list is not the same as an empty risk."""
    result = recommend([_candidate(ingredients=())], _profile())
    assert result.recommendations == ()
    assert result.unassessed_products[0].reason_code == NO_INGREDIENTS_RECORDED


def test_an_empty_catalog_returns_an_empty_recommendation_list() -> None:
    result = recommend([], _profile())
    assert result.recommendations == ()
    assert result.not_recommended == ()
    assert result.unassessed_products == ()
    assert result.is_empty is True


def test_the_notes_say_why_nothing_could_be_recommended() -> None:
    result = recommend([_candidate(verdict=INSUFFICIENT_EVIDENCE)], _profile())
    assert any("No product could be recommended" in note for note in result.notes)


def test_an_unrecognised_verdict_is_never_recommended() -> None:
    """A verdict this module does not know must be a reviewed decision, not a
    silent fall-through into the recommendation bucket."""
    result = recommend([_candidate(verdict="BRILLIANT")], _profile())
    assert result.recommendations == ()
    assert result.unassessed_products[0].reason_code == UNRECOGNISED_VERDICT


# --- the verdicts pass through unchanged ------------------------------------


def test_an_avoid_verdict_carries_its_reasons() -> None:
    reason = Reason(
        rule="sensitivity_avoid",
        ingredient="Fragrance",
        flag="sensitivity_flag",
        value="AVOID",
        severity=AVOID,
        explanation="Fragrance is flagged to avoid for sensitive skin.",
        source="A reviewed reference",
        confidence="HIGH",
    )
    result = recommend([_candidate("B", verdict=AVOID, reasons=(reason,))], _profile())
    entry = result.not_recommended[0]
    assert entry.reason_code == AVOID_VERDICT
    assert entry.reasons[0].source == "A reviewed reference"
    assert entry.verdict == AVOID


def test_an_okay_verdict_is_listed_rather_than_recommended() -> None:
    result = recommend([_candidate(verdict=OKAY)], _profile())
    assert result.recommendations == ()
    assert result.not_recommended[0].reason_code == OKAY_VERDICT


def test_the_engine_never_recomputes_a_verdict() -> None:
    """The verdict on every entry is the one the caller passed in."""
    result = recommend(
        [_candidate("A", verdict=OKAY), _candidate("B", verdict=AVOID)], _profile()
    )
    verdicts = {item.name: item.verdict for item in result.not_recommended}
    assert verdicts == {"A": OKAY, "B": AVOID}


# --- the cabinet -------------------------------------------------------------


def test_a_product_the_caller_owns_is_not_recommended_to_them() -> None:
    owned = OwnedProduct(product_id="id-Product", name="Product")
    result = recommend([_candidate("Product")], _profile(owned=(owned,)))
    assert result.recommendations == ()
    assert result.not_recommended[0].reason_code == ALREADY_OWNED


def test_ownership_is_matched_by_product_id_not_by_name() -> None:
    owned = OwnedProduct(product_id="something-else", name="Product")
    result = recommend([_candidate("Product")], _profile(owned=(owned,)))
    assert [item.name for item in result.recommendations] == ["Product"]


def test_an_owned_product_that_is_also_avoided_is_reported_as_owned() -> None:
    """The cabinet check runs first: telling someone to buy what they hold is
    the more confusing of the two things that are true about it."""
    owned = OwnedProduct(product_id="id-Product", name="Product")
    result = recommend([_candidate("Product", verdict=AVOID)], _profile(owned=(owned,)))
    assert result.not_recommended[0].reason_code == ALREADY_OWNED


# --- the budget --------------------------------------------------------------


def test_a_product_over_the_stated_ceiling_is_not_recommended() -> None:
    result = recommend(
        [_candidate("A", price=5000.0)], _profile(budget_range="UNDER_1500")
    )
    assert result.recommendations == ()
    assert result.not_recommended[0].reason_code == OVER_BUDGET


def test_a_product_at_the_stated_ceiling_is_recommended() -> None:
    result = recommend(
        [_candidate("A", price=1500.0)], _profile(budget_range="UNDER_1500")
    )
    assert [item.name for item in result.recommendations] == ["A"]


def test_every_budget_value_maps_to_a_ceiling_or_to_no_ceiling() -> None:
    assert set(BUDGET_CEILINGS) == {"UNDER_1500", "1500_TO_4000", "ABOVE_4000", "ANY"}
    assert BUDGET_CEILINGS["UNDER_1500"] == 1500.0
    assert BUDGET_CEILINGS["1500_TO_4000"] == 4000.0
    assert BUDGET_CEILINGS["ABOVE_4000"] is None
    assert BUDGET_CEILINGS["ANY"] is None


def test_an_unstated_budget_is_reported_as_not_checked() -> None:
    """A budget that was never stated is not a budget that was satisfied."""
    result = recommend([_candidate("A", price=99999.0)], _profile())
    assert result.budget_state == "NOT_STATED"
    assert result.budget_ceiling is None
    assert [item.name for item in result.recommendations] == ["A"]
    assert any("price was not checked" in note for note in result.notes)


def test_an_unrecognised_budget_is_not_silently_treated_as_any() -> None:
    result = recommend([_candidate("A", price=99999.0)], _profile(budget_range="CHEAP"))
    assert result.budget_state == "UNRECOGNISED"
    assert result.budget_ceiling is None
    assert any("not recognised" in note for note in result.notes)


def test_an_explicit_any_budget_is_distinguishable_from_no_budget() -> None:
    stated = recommend([_candidate("A")], _profile(budget_range="ANY"))
    unstated = recommend([_candidate("A")], _profile())
    assert stated.budget_state == "NO_CEILING"
    assert unstated.budget_state == "NOT_STATED"


def test_a_budget_value_is_matched_case_insensitively() -> None:
    result = recommend([_candidate("A", price=5000.0)], _profile(budget_range="under_1500"))
    assert result.not_recommended[0].reason_code == OVER_BUDGET


def test_a_product_with_no_price_is_not_recommended() -> None:
    result = recommend([_candidate("A", price=None)], _profile(budget_range="ANY"))
    assert result.recommendations == ()
    assert result.not_recommended[0].reason_code == PRICE_NOT_RECORDED


def test_a_non_positive_price_is_a_catalog_defect_not_a_free_product() -> None:
    result = recommend([_candidate("A", price=0.0)], _profile(budget_range="ANY"))
    assert result.recommendations == ()
    assert result.not_recommended[0].reason_code == PRICE_NOT_USABLE


# --- the order ---------------------------------------------------------------


def test_the_order_is_structural_and_says_so() -> None:
    result = recommend([_candidate("A")], _profile())
    assert any("not ranked by quality" in note for note in result.notes)


def test_a_product_filling_a_role_gap_comes_first() -> None:
    owned = (OwnedProduct(product_id="owned-1", name="Mine", routine_role="CLEANSER"),)
    result = recommend(
        [
            _candidate("Alpha", routine_role="CLEANSER"),
            _candidate("Beta", routine_role="MOISTURIZER"),
        ],
        _profile(owned=owned),
    )
    assert [item.name for item in result.recommendations] == ["Beta", "Alpha"]


def test_a_product_with_no_routine_role_never_fills_a_gap() -> None:
    """An unknown role is not a missing role."""
    owned = (OwnedProduct(product_id="owned-1", name="Mine", routine_role="CLEANSER"),)
    result = recommend(
        [_candidate("Alpha", routine_role=None)], _profile(owned=owned)
    )
    assert result.recommendations[0].fills_role_gap is False


def test_the_order_is_deterministic_for_the_same_catalog() -> None:
    candidates = [_candidate("B"), _candidate("A"), _candidate("C")]
    first = recommend(candidates, _profile())
    second = recommend(list(reversed(candidates)), _profile())
    assert [item.name for item in first.recommendations] == [
        item.name for item in second.recommendations
    ]


def test_the_order_does_not_depend_on_price() -> None:
    """Cheapness is not the thing being recommended."""
    result = recommend(
        [_candidate("Zeta", price=100.0), _candidate("Alpha", price=9000.0)],
        _profile(budget_range="ANY"),
    )
    assert [item.name for item in result.recommendations] == ["Alpha", "Zeta"]


# --- diversity ---------------------------------------------------------------


def test_a_brand_is_capped_in_the_list() -> None:
    candidates = [
        _candidate(f"P{index}", brand="Same", routine_role=f"ROLE_{index}")
        for index in range(MAX_PER_BRAND + 1)
    ]
    result = recommend(candidates, _profile(budget_range="ANY"))
    assert len(result.recommendations) == MAX_PER_BRAND
    assert result.not_recommended[0].reason_code == DIVERSITY_CAP


def test_a_role_is_capped_in_the_list() -> None:
    candidates = [
        _candidate(f"P{index}", brand=f"Brand{index}", routine_role="CLEANSER")
        for index in range(MAX_PER_ROLE + 1)
    ]
    result = recommend(candidates, _profile(budget_range="ANY"))
    assert len(result.recommendations) == MAX_PER_ROLE
    assert result.not_recommended[0].reason_code == DIVERSITY_CAP


def test_a_capped_product_says_the_cap_is_not_a_judgement() -> None:
    candidates = [
        _candidate(f"P{index}", brand="Same", routine_role=f"ROLE_{index}")
        for index in range(MAX_PER_BRAND + 1)
    ]
    result = recommend(candidates, _profile(budget_range="ANY"))
    capped = [item for item in result.not_recommended if item.reason_code == DIVERSITY_CAP]
    assert capped
    assert "not a judgement about the product" in capped[0].explanation


def test_a_product_with_no_brand_is_never_capped_by_brand() -> None:
    """An unknown brand is not a shared brand.

    The roles are distinct so this exercises the brand cap alone — the role cap
    would otherwise fire first and pass the test for the wrong reason.
    """
    candidates = [
        _candidate(f"P{index}", brand=None, routine_role=f"ROLE_{index}")
        for index in range(4)
    ]
    result = recommend(candidates, _profile(budget_range="ANY"))
    assert len(result.recommendations) == 4


# --- the limit ---------------------------------------------------------------


def test_the_limit_is_clamped_rather_than_rejected() -> None:
    candidates = [_candidate(f"P{index}", brand=f"B{index}") for index in range(5)]
    result = recommend(candidates, _profile(budget_range="ANY"), limit=1)
    assert len(result.recommendations) == 1
    assert result.totals["over_limit"] == 4


def test_a_limit_above_the_maximum_is_clamped_to_it() -> None:
    result = recommend([_candidate("A")], _profile(budget_range="ANY"), limit=10_000)
    assert len(result.recommendations) <= MAX_LIMIT


def test_a_limit_of_zero_is_clamped_to_one() -> None:
    result = recommend([_candidate("A")], _profile(budget_range="ANY"), limit=0)
    assert len(result.recommendations) == 1


# --- content similarity ------------------------------------------------------


def test_shared_ingredients_are_reported_not_scored() -> None:
    owned = (OwnedProduct(product_id="owned-1", name="Mine", ingredients=("Glycerin", "Panthenol")),)
    result = recommend(
        [_candidate("A", ingredients=("Glycerin", "Panthenol", "Water"))],
        _profile(budget_range="ANY", owned=owned),
    )
    entry = result.recommendations[0]
    assert entry.similar_to == "Mine"
    assert entry.shared_ingredients == ("glycerin", "panthenol")


def test_overlap_does_not_change_the_order() -> None:
    """Overlap is a statement about the catalog, not about whether a product
    suits the caller."""
    owned = (OwnedProduct(product_id="owned-1", name="Mine", ingredients=("Water",)),)
    result = recommend(
        [
            _candidate("Zeta", ingredients=("Water", "Glycerin")),
            _candidate("Alpha", ingredients=("Niacinamide",)),
        ],
        _profile(budget_range="ANY", owned=owned),
    )
    assert [item.name for item in result.recommendations] == ["Alpha", "Zeta"]


def test_no_overlap_reports_nothing() -> None:
    owned = (OwnedProduct(product_id="owned-1", name="Mine", ingredients=("Water",)),)
    result = recommend(
        [_candidate("A", ingredients=("Glycerin",))],
        _profile(budget_range="ANY", owned=owned),
    )
    assert result.recommendations[0].similar_to is None
    assert result.recommendations[0].shared_ingredients == ()


def test_the_most_overlapping_owned_product_is_named() -> None:
    owned = (
        OwnedProduct(product_id="owned-1", name="One", ingredients=("Water",)),
        OwnedProduct(product_id="owned-2", name="Two", ingredients=("Water", "Glycerin")),
    )
    result = recommend(
        [_candidate("A", ingredients=("Water", "Glycerin"))],
        _profile(budget_range="ANY", owned=owned),
    )
    assert result.recommendations[0].similar_to == "Two"


def test_ingredient_overlap_ignores_case_and_blank_names() -> None:
    owned = (OwnedProduct(product_id="owned-1", name="Mine", ingredients=("  glycerin ",)),)
    result = recommend(
        [_candidate("A", ingredients=("Glycerin", "  "))],
        _profile(budget_range="ANY", owned=owned),
    )
    assert result.recommendations[0].shared_ingredients == ("glycerin",)


# --- the response shape ------------------------------------------------------


def test_the_result_carries_no_score_rating_rank_or_percent() -> None:
    result = recommend([_candidate("A")], _profile(budget_range="ANY"))
    payload = result.to_dict()
    forbidden = {"score", "rating", "rank", "percent", "points", "confidence_score"}
    assert forbidden.isdisjoint(payload.keys())


def test_no_listed_product_carries_a_score_field() -> None:
    result = recommend([_candidate("A")], _profile(budget_range="ANY"))
    entry = result.recommendations[0].to_dict()
    assert "score" not in entry
    assert "rating" not in entry
    assert "rank" not in entry


def test_every_bucket_entry_carries_a_reason_code_or_is_a_recommendation() -> None:
    result = recommend(
        [
            _candidate("A", verdict=GOOD),
            _candidate("B", verdict=OKAY),
            _candidate("C", verdict=AVOID),
            _candidate("D", verdict=INSUFFICIENT_EVIDENCE),
        ],
        _profile(budget_range="ANY"),
    )
    assert result.recommendations[0].reason_code is None
    assert all(item.reason_code for item in result.not_recommended)
    assert all(item.reason_code for item in result.unassessed_products)


def test_the_totals_count_the_true_buckets_not_the_capped_list() -> None:
    unassessed = [_candidate(f"U{index}", verdict=INSUFFICIENT_EVIDENCE) for index in range(60)]
    result = recommend(unassessed, _profile(budget_range="ANY"))
    assert result.totals["unassessed_products"] == 60
    assert len(result.unassessed_products) < 60


# --- the missing signals -----------------------------------------------------


def test_a_missing_signal_is_reported_with_its_reason() -> None:
    signals = (MissingSignal(signal="rating", reason="There is no rating table."),)
    result = recommend(
        [_candidate("A")], _profile(budget_range="ANY"), missing_signals=signals
    )
    assert result.missing_signals[0].signal == "rating"
    assert any("There is no rating table." in note for note in result.notes)


def test_a_missing_signal_is_reported_even_when_nothing_is_recommended() -> None:
    """A reader who is not told a signal does not exist will assume it was used."""
    signals = (MissingSignal(signal="availability", reason="No approved listing exists."),)
    result = recommend([], _profile(), missing_signals=signals)
    assert result.missing_signals
    assert any("No approved listing exists." in note for note in result.notes)


def test_a_missing_signal_never_filters_a_product() -> None:
    """A filter that cannot be evaluated would empty the list for a reason that
    is really an infrastructure gap."""
    signals = (MissingSignal(signal="availability", reason="No approved listing exists."),)
    result = recommend(
        [_candidate("A")], _profile(budget_range="ANY"), missing_signals=signals
    )
    assert [item.name for item in result.recommendations] == ["A"]


# --- the serialised form -----------------------------------------------------


def test_the_serialised_form_carries_all_three_buckets_and_the_totals() -> None:
    result = recommend([_candidate("A")], _profile(budget_range="ANY"))
    payload = result.to_dict()
    assert {"recommendations", "not_recommended", "unassessed_products"} <= payload.keys()
    assert "totals" in payload
    assert "missing_signals" in payload


@pytest.mark.parametrize(
    "verdict,expected_bucket",
    [
        (GOOD, "recommendations"),
        (OKAY, "not_recommended"),
        (AVOID, "not_recommended"),
        (INSUFFICIENT_EVIDENCE, "unassessed_products"),
    ],
)
def test_each_verdict_lands_in_exactly_one_bucket(verdict: str, expected_bucket: str) -> None:
    result = recommend([_candidate("A", verdict=verdict)], _profile(budget_range="ANY"))
    counts = {
        "recommendations": len(result.recommendations),
        "not_recommended": len(result.not_recommended),
        "unassessed_products": len(result.unassessed_products),
    }
    assert counts[expected_bucket] == 1
    assert sum(counts.values()) == 1


# --- what the source is allowed to read --------------------------------------


def _package_sources() -> list[pathlib.Path]:
    return sorted(pathlib.Path("ai/recommendation").glob("*.py"))


def test_sponsored_placement_is_never_read() -> None:
    """A recommendation list whose order a payment can move is a list nobody can
    trust.

    Read from the AST rather than from the source text: the docstrings say the
    word `is_sponsored` on purpose, so a text search would fail for a reason that
    has nothing to do with the property. What must not exist is an *attribute
    access*, which is the only way the value could reach a decision.
    """
    for path in _package_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr != "is_sponsored", (
                    f"{path.name} reads `is_sponsored`; sponsored placement must "
                    "never influence which bucket a product lands in or where it "
                    "appears."
                )


def test_the_engine_never_reads_a_listing_at_all() -> None:
    """The engine is pure: no session, no ORM, no listing. A listing cannot
    influence the order of a list that never sees one."""
    tree = ast.parse(pathlib.Path("ai/recommendation/engine.py").read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not any("models" in name for name in imported)
    assert not any("sqlalchemy" in name for name in imported)


def test_the_engine_calls_no_model_and_reads_no_photograph() -> None:
    """There is no AI output in this path, so there is nothing to demo-flag."""
    source = pathlib.Path("ai/recommendation/engine.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    forbidden = {"torch", "numpy", "PIL", "ai.inference"}
    assert forbidden.isdisjoint(imported)
