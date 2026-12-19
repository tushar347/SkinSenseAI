"""The release gate: a model may only be activated if it passes `config/eval_gates.yaml`.

The rule this enforces is M3's core guarantee — *until a model passes the gate,
no AI result may be presented as real*. The UI and the API already carry the demo
flag, but before this module nothing checked the gate at all: `activate_model`
retired the previous ACTIVE row, set `status = "ACTIVE"` and committed, so an
admin could put an unevaluated checkpoint into service and every scan would
answer `is_mock: false`.

Three properties, all of which fail **closed**:

* **An unset threshold is not a free pass.** `null` means "the owner has not
  chosen a number", which is not the same as "no minimum". Any threshold still
  `null` fails the gate, so the shipped file — which is entirely `null` — passes
  no model at all.
* **A typo cannot silently disable a check.** A key under `thresholds` that this
  module does not know about fails the gate rather than being ignored, so
  `macro_f1_min` cannot quietly drop the `macro_f1` floor.
* **An unreadable or malformed gate file refuses activation.** The file decides
  whether a medical-adjacent result may be served, so not being able to read it
  must never mean "allow".

A fairness threshold cannot be satisfied by a report that has no groups. An
absent or empty `per_skin_tone` breakdown therefore fails while the threshold is
set: "not measured" must not read as "measured and fine".

The evaluation report this reads is shaped by `ai/evaluation/report.py`, which
guarantees the group fields are present even when empty.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai.evaluation.report import build_eval_report

GATE_PATH = Path("config/eval_gates.yaml")

# The value that marks the shipped file as not yet owned. Setting every threshold
# is necessary but not sufficient: this sentinel must be changed too, so that a
# half-edited file cannot start passing by accident.
PLACEHOLDER_STATUS = "PLACEHOLDER_OWNER_MUST_SET"
ACTIVE_STATUS = "ACTIVE"

# threshold key -> (direction, report field, group field or None)
#
# `direction` is "min" when the metric must be at least the threshold and "max"
# when it must be at most it. A group field means the threshold applies to that
# metric **inside every group** of the named breakdown rather than to a scalar.
THRESHOLD_SPECS: dict[str, tuple[str, str, str | None]] = {
    "macro_f1": ("min", "macro_f1", None),
    "balanced_accuracy": ("min", "balanced_accuracy", None),
    "weighted_f1": ("min", "weighted_f1", None),
    "max_expected_calibration_error": ("max", "expected_calibration_error", None),
    "max_abstention_rate": ("max", "abstention_rate", None),
    "min_per_skin_tone_macro_f1": ("min", "macro_f1", "per_skin_tone"),
    "min_per_lighting_macro_f1": ("min", "macro_f1", "per_lighting"),
}


class GateConfigurationError(RuntimeError):
    """The gate file is missing, unreadable or malformed."""


@dataclass
class GateCheck:
    name: str
    ok: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class GateDecision:
    passed: bool
    checks: list[GateCheck] = field(default_factory=list)

    @property
    def failures(self) -> list[GateCheck]:
        return [check for check in self.checks if not check.ok]

    @property
    def reasons(self) -> list[str]:
        return [f"{check.name}: {check.detail}" for check in self.failures]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checks": [check.to_dict() for check in self.checks],
            "failures": self.reasons,
        }


def load_gate_config(path: Path | None = None) -> dict[str, Any]:
    """Read and validate the gate file.

    Raises `GateConfigurationError` rather than returning something partial: a
    caller that gets a dict back can trust that it describes the whole gate.
    """
    import yaml

    gate_path = path or GATE_PATH
    try:
        raw = gate_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GateConfigurationError(f"Could not read {gate_path}: {exc}") from exc
    try:
        config = yaml.safe_load(raw)
    except Exception as exc:  # yaml raises a family of errors, none of them useful here
        raise GateConfigurationError(f"{gate_path} is not valid YAML: {exc}") from exc

    if not isinstance(config, dict):
        raise GateConfigurationError(f"{gate_path} must be a mapping at the top level")
    thresholds = config.get("thresholds")
    if not isinstance(thresholds, dict):
        raise GateConfigurationError(f"{gate_path} must contain a 'thresholds' mapping")

    unknown = sorted(set(thresholds) - set(THRESHOLD_SPECS))
    if unknown:
        raise GateConfigurationError(
            f"{gate_path} declares threshold(s) this gate does not implement: {unknown}. "
            f"Known thresholds: {sorted(THRESHOLD_SPECS)}"
        )
    return config


def _is_number(value: Any) -> bool:
    # bool is an int subclass; a threshold written as `true` is a mistake, not a 1.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _scalar_check(name: str, direction: str, threshold: Any, actual: Any) -> GateCheck:
    if threshold is None:
        return GateCheck(name, False, "threshold is not set; the owner must choose a value")
    if not _is_number(threshold):
        return GateCheck(name, False, f"threshold is {threshold!r}, which is not a number")
    if not _is_number(actual):
        return GateCheck(name, False, "the evaluation report has no numeric value for this metric")
    ok = actual >= threshold if direction == "min" else actual <= threshold
    comparison = ">=" if direction == "min" else "<="
    return GateCheck(
        name,
        ok,
        f"{actual} {comparison} {threshold}" if ok else f"{actual} is not {comparison} {threshold}",
    )


def _group_checks(name: str, direction: str, threshold: Any, groups: Any) -> list[GateCheck]:
    """One check per group, plus one that refuses a breakdown with no groups."""
    if threshold is None:
        return [GateCheck(name, False, "threshold is not set; the owner must choose a value")]
    if not _is_number(threshold):
        return [GateCheck(name, False, f"threshold is {threshold!r}, which is not a number")]
    if not isinstance(groups, dict) or not groups:
        return [
            GateCheck(
                name,
                False,
                "the evaluation report has no groups for this breakdown, so the threshold "
                "cannot be evidenced. A model evaluated without per-group data cannot pass "
                "while this threshold is set.",
            )
        ]

    checks: list[GateCheck] = []
    for group, values in sorted(groups.items()):
        check_name = f"{name}[{group}]"
        if not isinstance(values, dict):
            checks.append(GateCheck(check_name, False, "group entry is not a mapping"))
            continue
        checks.append(_scalar_check(check_name, direction, threshold, values.get("macro_f1")))
    return checks


def evaluate(metrics: dict[str, Any] | None, config: dict[str, Any] | None = None) -> GateDecision:
    """Decide whether an evaluation report passes the gate.

    Never raises. A gate file that cannot be read or understood is a refusal, not
    an error the caller has to handle — the answer to "may this model serve
    results" must be available even when the file that decides it is broken.
    """
    try:
        resolved = config if config is not None else load_gate_config()
        if not isinstance(resolved, dict) or not isinstance(resolved.get("thresholds"), dict):
            raise GateConfigurationError("gate configuration must contain a 'thresholds' mapping")
        unknown = sorted(set(resolved["thresholds"]) - set(THRESHOLD_SPECS))
        if unknown:
            raise GateConfigurationError(f"unknown threshold(s): {unknown}")
    except GateConfigurationError as exc:
        return GateDecision(False, [GateCheck("gate_config", False, str(exc))])

    checks: list[GateCheck] = []

    status = resolved.get("status")
    if status != ACTIVE_STATUS:
        checks.append(
            GateCheck(
                "gate_status",
                False,
                f"status is {status!r}; the owner must set it to {ACTIVE_STATUS!r} once the "
                "thresholds below are chosen",
            )
        )

    report = build_eval_report(metrics)
    thresholds = resolved["thresholds"]
    for name, (direction, report_field, group_field) in THRESHOLD_SPECS.items():
        threshold = thresholds.get(name)
        if group_field is None:
            checks.append(_scalar_check(name, direction, threshold, report.get(report_field)))
        else:
            checks.extend(_group_checks(name, direction, threshold, report.get(group_field)))

    return GateDecision(not any(check for check in checks if not check.ok), checks)
