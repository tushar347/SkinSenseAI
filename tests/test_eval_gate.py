"""The release gate, and the report shape it reads.

M3's guarantee is that *until a model passes `config/eval_gates.yaml`, no AI
result may be presented as real*. The UI and the API already carry the demo flag;
what was missing was the gate itself, and nothing checked it. These tests pin the
gate's fail-closed behaviour and the one property that makes it meaningful: the
shipped file passes **nothing**, because every threshold in it is a placeholder
the owner has not set.

They also pin the report shape. Per-skin-tone and per-lighting fields must exist
even when empty, because "not measured" and "measured and clean" must never look
the same to a gate that is trying to tell them apart.
"""

import json
from pathlib import Path

import pytest
import yaml

from ai.evaluation.gate import (
    ACTIVE_STATUS,
    GATE_PATH,
    PLACEHOLDER_STATUS,
    THRESHOLD_SPECS,
    GateConfigurationError,
    evaluate,
    load_gate_config,
)
from ai.evaluation.report import REQUIRED_REPORT_FIELDS, build_eval_report

# A report with every scalar measured and both breakdowns populated.
PASSING_METRICS = {
    "accuracy": 0.90,
    "balanced_accuracy": 0.88,
    "macro_precision": 0.87,
    "macro_recall": 0.88,
    "macro_f1": 0.86,
    "weighted_f1": 0.89,
    "expected_calibration_error": 0.04,
    "abstention_rate": 0.08,
    "per_class": {"AD": {"precision": 0.9, "recall": 0.9, "f1-score": 0.9}},
    "per_skin_tone": {"III": {"macro_f1": 0.84}, "IV": {"macro_f1": 0.82}},
    "per_lighting": {"daylight": {"macro_f1": 0.85}, "indoor": {"macro_f1": 0.81}},
    "confusion_matrix": [[1, 0], [0, 1]],
}

# A gate that PASSING_METRICS satisfies. Used to prove the gate can pass at all;
# without it every test here would pass for the wrong reason.
OPEN_GATE = {
    "version": 1,
    "status": ACTIVE_STATUS,
    "thresholds": {
        "macro_f1": 0.80,
        "balanced_accuracy": 0.80,
        "weighted_f1": 0.80,
        "max_expected_calibration_error": 0.10,
        "max_abstention_rate": 0.20,
        "min_per_skin_tone_macro_f1": 0.75,
        "min_per_lighting_macro_f1": 0.75,
    },
}


def _gate(**threshold_overrides) -> dict:
    thresholds = dict(OPEN_GATE["thresholds"])
    thresholds.update(threshold_overrides)
    return {"version": 1, "status": ACTIVE_STATUS, "thresholds": thresholds}


# --- the shipped file passes nothing --------------------------------------------


def test_the_shipped_gate_file_exists_and_is_readable() -> None:
    """The whole guarantee rests on this file; a missing one must not be silent."""
    config = load_gate_config()
    assert isinstance(config["thresholds"], dict)


def test_the_shipped_gate_file_still_declares_itself_a_placeholder() -> None:
    """The repository must not choose the thresholds.

    Setting the numbers is an owner decision about an acceptable error rate on
    the target population. A file that quietly started passing would make an
    unreviewed model look reviewed, so this test fails if the sentinel is ever
    changed without the owner doing it.
    """
    assert load_gate_config()["status"] == PLACEHOLDER_STATUS


def test_every_shipped_threshold_is_unset() -> None:
    """`null` is not "no minimum" — it is "not chosen yet"."""
    thresholds = load_gate_config()["thresholds"]
    assert thresholds, "the shipped file declares no thresholds at all"
    assert all(value is None for value in thresholds.values()), thresholds


def test_the_shipped_gate_refuses_a_perfect_model() -> None:
    """The property the M3 rule depends on: nothing passes while thresholds are unset."""
    decision = evaluate(PASSING_METRICS)
    assert decision.passed is False
    assert decision.reasons


def test_the_shipped_gate_refuses_an_empty_report() -> None:
    assert evaluate({}).passed is False
    assert evaluate(None).passed is False


# --- a gate that can pass, does -------------------------------------------------


def test_a_complete_report_passes_an_owned_gate() -> None:
    decision = evaluate(PASSING_METRICS, OPEN_GATE)
    assert decision.passed is True, decision.reasons
    assert decision.failures == []


def test_a_passing_decision_still_records_every_check() -> None:
    """The checks are the evidence, not just a boolean."""
    decision = evaluate(PASSING_METRICS, OPEN_GATE)
    names = {check.name for check in decision.checks}
    # A scalar threshold is one check under its own name.
    scalar = {name for name, spec in THRESHOLD_SPECS.items() if spec[2] is None}
    assert scalar <= names
    # A group threshold is one check **per group**, so a weak subgroup cannot
    # hide inside an aggregate, and the failure names the group.
    assert "min_per_skin_tone_macro_f1[III]" in names
    assert "min_per_skin_tone_macro_f1[IV]" in names
    assert "min_per_lighting_macro_f1[indoor]" in names


# --- directions -----------------------------------------------------------------


def test_a_minimum_threshold_fails_below_it() -> None:
    decision = evaluate(dict(PASSING_METRICS, macro_f1=0.79), _gate())
    assert decision.passed is False
    assert any("macro_f1" in reason for reason in decision.reasons)


def test_a_minimum_threshold_passes_exactly_at_it() -> None:
    assert evaluate(dict(PASSING_METRICS, macro_f1=0.80), _gate()).passed is True


def test_a_maximum_threshold_fails_above_it() -> None:
    decision = evaluate(dict(PASSING_METRICS, expected_calibration_error=0.11), _gate())
    assert decision.passed is False
    assert any("max_expected_calibration_error" in reason for reason in decision.reasons)


def test_a_maximum_threshold_passes_exactly_at_it() -> None:
    assert evaluate(dict(PASSING_METRICS, abstention_rate=0.20), _gate()).passed is True


# --- fairness cannot be satisfied by an empty breakdown --------------------------


def test_an_absent_skin_tone_breakdown_fails_a_fairness_threshold() -> None:
    """The reason the report fields must exist even when empty.

    "Not measured" must not read as "measured and fine". A report with no
    per-skin-tone groups cannot evidence a per-skin-tone floor, so it fails.
    """
    without_groups = {key: value for key, value in PASSING_METRICS.items() if key != "per_skin_tone"}
    decision = evaluate(without_groups, _gate())
    assert decision.passed is False
    assert any("min_per_skin_tone_macro_f1" in reason for reason in decision.reasons)


def test_an_empty_skin_tone_breakdown_fails_a_fairness_threshold() -> None:
    decision = evaluate(dict(PASSING_METRICS, per_skin_tone={}), _gate())
    assert decision.passed is False
    assert any("min_per_skin_tone_macro_f1" in reason for reason in decision.reasons)


def test_a_weak_subgroup_fails_even_when_the_aggregate_is_fine() -> None:
    """An aggregate number must not hide the group it was worst on."""
    decision = evaluate(
        dict(PASSING_METRICS, per_skin_tone={"III": {"macro_f1": 0.9}, "V": {"macro_f1": 0.40}}),
        _gate(),
    )
    assert decision.passed is False
    assert any("min_per_skin_tone_macro_f1[V]" in reason for reason in decision.reasons)


def test_a_group_without_the_metric_fails() -> None:
    decision = evaluate(dict(PASSING_METRICS, per_skin_tone={"III": {}}), _gate())
    assert decision.passed is False


def test_a_group_entry_that_is_not_a_mapping_fails() -> None:
    decision = evaluate(dict(PASSING_METRICS, per_skin_tone={"III": 0.9}), _gate())
    assert decision.passed is False


def test_a_group_threshold_is_skipped_when_the_owner_has_not_set_it() -> None:
    """Unset is still a refusal, but it must not report a fabricated metric."""
    decision = evaluate(PASSING_METRICS, _gate(min_per_skin_tone_macro_f1=None))
    assert decision.passed is False
    assert any("not set" in reason for reason in decision.reasons)


# --- a missing measurement is not a zero ----------------------------------------


def test_a_metric_absent_from_the_report_fails_rather_than_counting_as_zero() -> None:
    """A zero would read as a measurement, and the gate would compare it as one."""
    without_ece = {key: value for key, value in PASSING_METRICS.items() if key != "expected_calibration_error"}
    decision = evaluate(without_ece, _gate())
    assert decision.passed is False
    assert any("no numeric value" in reason for reason in decision.reasons)


# --- fail closed on configuration ----------------------------------------------


def test_a_typo_in_a_threshold_name_fails_rather_than_disabling_the_check() -> None:
    """`macro_f1_min` must not silently drop the `macro_f1` floor."""
    decision = evaluate(PASSING_METRICS, {"status": ACTIVE_STATUS, "thresholds": {"macro_f1_min": 0.1}})
    assert decision.passed is False
    assert any("unknown threshold" in reason for reason in decision.reasons)


def test_load_gate_config_rejects_an_unknown_threshold(tmp_path: Path) -> None:
    path = tmp_path / "gates.yaml"
    path.write_text(yaml.safe_dump({"thresholds": {"macro_f1_min": 0.1}}), encoding="utf-8")
    with pytest.raises(GateConfigurationError) as error:
        load_gate_config(path)
    assert "macro_f1_min" in str(error.value)


def test_a_gate_without_a_thresholds_mapping_fails() -> None:
    assert evaluate(PASSING_METRICS, {"status": ACTIVE_STATUS}).passed is False


def test_an_unreadable_gate_file_fails_rather_than_allowing(tmp_path: Path) -> None:
    """The file decides whether a medical-adjacent result may be served."""
    decision = evaluate(PASSING_METRICS, {"status": ACTIVE_STATUS, "thresholds": None})
    assert decision.passed is False


def test_a_missing_gate_file_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.GATE_PATH", tmp_path / "absent.yaml")
    decision = evaluate(PASSING_METRICS)
    assert decision.passed is False
    assert any("gate_config" in reason for reason in decision.reasons)


def test_a_malformed_gate_file_fails(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "gates.yaml"
    path.write_text("thresholds: [unclosed\n", encoding="utf-8")
    monkeypatch.setattr("ai.evaluation.gate.GATE_PATH", path)
    decision = evaluate(PASSING_METRICS)
    assert decision.passed is False
    assert any("not valid YAML" in reason for reason in decision.reasons)


def test_a_non_mapping_gate_file_fails(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "gates.yaml"
    path.write_text("- not\n- a mapping\n", encoding="utf-8")
    monkeypatch.setattr("ai.evaluation.gate.GATE_PATH", path)
    assert evaluate(PASSING_METRICS).passed is False


def test_the_placeholder_status_blocks_a_fully_configured_gate() -> None:
    """Setting the numbers is necessary but not sufficient.

    Otherwise a half-edited file — thresholds filled in, ownership not yet
    confirmed — could start passing models by accident.
    """
    decision = evaluate(PASSING_METRICS, dict(OPEN_GATE, status=PLACEHOLDER_STATUS))
    assert decision.passed is False
    assert any("gate_status" in reason for reason in decision.reasons)


def test_a_boolean_threshold_is_rejected() -> None:
    """`true` is not 1. A threshold written as a boolean is a mistake."""
    decision = evaluate(PASSING_METRICS, _gate(macro_f1=True))
    assert decision.passed is False
    assert any("not a number" in reason for reason in decision.reasons)


def test_a_string_threshold_is_rejected() -> None:
    decision = evaluate(PASSING_METRICS, _gate(macro_f1="0.8"))
    assert decision.passed is False


def test_a_threshold_missing_from_the_file_fails() -> None:
    """An absent key is not an absent check."""
    partial = {"status": ACTIVE_STATUS, "thresholds": {"macro_f1": 0.5}}
    decision = evaluate(PASSING_METRICS, partial)
    assert decision.passed is False
    assert any("balanced_accuracy" in reason for reason in decision.reasons)


def test_evaluate_never_raises_on_a_broken_gate() -> None:
    """The caller asks "may this serve"; it must always get an answer."""
    for config in (None, {}, {"thresholds": []}, {"status": ACTIVE_STATUS, "thresholds": {"x": 1}}):
        assert evaluate(PASSING_METRICS, config).passed is False


def test_the_shipped_file_matches_the_implemented_thresholds() -> None:
    """A threshold in the file that the gate does not implement would be a check
    that never runs, which is exactly the silent failure this module exists to
    prevent."""
    assert set(load_gate_config()["thresholds"]) == set(THRESHOLD_SPECS)


# --- the report shape -----------------------------------------------------------


def test_the_report_always_carries_every_required_field() -> None:
    report = build_eval_report({})
    for field in REQUIRED_REPORT_FIELDS:
        assert field in report, field


def test_the_report_carries_per_skin_tone_and_per_lighting_when_empty() -> None:
    """M3 requires these fields to exist even when empty."""
    report = build_eval_report({"macro_f1": 0.5})
    assert report["per_skin_tone"] == {}
    assert report["per_lighting"] == {}


def test_the_report_leaves_an_unmeasured_metric_as_none_not_zero() -> None:
    report = build_eval_report({"macro_f1": 0.5})
    assert report["abstention_rate"] is None
    assert report["expected_calibration_error"] is None


def test_the_report_preserves_a_measured_value() -> None:
    assert build_eval_report({"macro_f1": 0.5})["macro_f1"] == 0.5


def test_the_report_keeps_a_key_it_does_not_know_about() -> None:
    """A later harness must be able to add a metric without this dropping it."""
    assert build_eval_report({"golden_set_f1": 0.7})["golden_set_f1"] == 0.7


def test_the_report_normalises_a_malformed_breakdown_to_empty() -> None:
    """Emptying fails closed: the gate treats an empty breakdown as unverifiable."""
    report = build_eval_report({"per_skin_tone": "not-a-mapping"})
    assert report["per_skin_tone"] == {}


def test_the_report_tolerates_a_non_dict_source() -> None:
    assert build_eval_report(None)["per_skin_tone"] == {}
    assert build_eval_report("nonsense")["macro_f1"] is None


def test_the_report_rejects_a_boolean_metric() -> None:
    """`True` would otherwise be compared as 1.0 and pass any floor."""
    assert build_eval_report({"macro_f1": True})["macro_f1"] is None


def test_the_report_is_json_serialisable() -> None:
    """It is written to `metrics.json` and stored in a JSON column."""
    json.dumps(build_eval_report(PASSING_METRICS))


def test_the_real_smoke_run_metrics_would_gain_the_group_fields() -> None:
    """The shape an existing `metrics.json` has: no per-group data at all.

    `ai/models/micro_smoke_fixed_20260925_023528/metrics.json` is gitignored, so
    it cannot be read here; this mirrors its key set. Those runs carry no
    skin-tone or lighting labels, so the builder must add the fields empty
    rather than leave them absent.
    """
    smoke = {
        "accuracy": 0.4,
        "balanced_accuracy": 0.4,
        "macro_precision": 0.4,
        "macro_recall": 0.4,
        "macro_f1": 0.4,
        "weighted_f1": 0.4,
        "per_class": {},
        "confusion_matrix": [],
        "expected_calibration_error": 0.1,
    }
    report = build_eval_report(smoke)
    assert "per_skin_tone" not in smoke
    assert report["per_skin_tone"] == {}
    assert report["per_lighting"] == {}
    assert report["abstention_rate"] is None
    # An artifact with this shape cannot pass a gate that sets a fairness floor.
    assert evaluate(report, OPEN_GATE).passed is False


def test_the_gate_path_is_the_documented_file() -> None:
    assert GATE_PATH == Path("config/eval_gates.yaml")
