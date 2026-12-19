"""The evaluation report shape.

M3 requires that per-skin-tone evaluation fields exist in the eval report **even
when empty**. The reason is that "no fairness data" and "fairness data that came
out clean" must never look the same: a report that omits `per_skin_tone` reads as
though the breakdown was considered, while an empty one says plainly that it was
not measured. SkinDisNet carries no skin-tone labels today, so every report this
repository can actually produce has those groups empty — and saying so is the
honest answer, not a gap to paper over.

`build_eval_report` is the single place that shape is decided, so the training
run that writes `metrics.json` and the gate that reads it cannot drift apart.
"""

from typing import Any

REPORT_SCHEMA_VERSION = 1

# Scalar metrics. A missing one stays `None` rather than becoming 0.0: a zero
# would read as a measurement, and the gate would then compare it against a
# threshold as though it were one.
_SCALAR_FIELDS = (
    "accuracy",
    "balanced_accuracy",
    "macro_precision",
    "macro_recall",
    "macro_f1",
    "weighted_f1",
    "expected_calibration_error",
    "abstention_rate",
)

# Group breakdowns, keyed by group name. Always present, possibly empty.
_MAPPING_FIELDS = ("per_class", "per_skin_tone", "per_lighting")

_SEQUENCE_FIELDS = ("confusion_matrix",)

REQUIRED_REPORT_FIELDS = _SCALAR_FIELDS + _MAPPING_FIELDS + _SEQUENCE_FIELDS


def build_eval_report(metrics: dict[str, Any] | None) -> dict[str, Any]:
    """Return `metrics` with every required field present.

    Fields the source does not carry are added empty, never invented. Keys the
    source has and this module does not know about are preserved, so a later
    harness can add a metric without a change here dropping it.
    """
    source = metrics if isinstance(metrics, dict) else {}
    report: dict[str, Any] = {"report_schema_version": REPORT_SCHEMA_VERSION}

    for field in _SCALAR_FIELDS:
        value = source.get(field)
        report[field] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    for field in _MAPPING_FIELDS:
        value = source.get(field)
        # A non-mapping here is normalised to empty rather than raising: the
        # value comes from a file on disk or a JSON column, and the gate treats
        # an empty breakdown as unverifiable, so emptying it fails closed.
        report[field] = value if isinstance(value, dict) else {}

    for field in _SEQUENCE_FIELDS:
        value = source.get(field)
        report[field] = value if isinstance(value, list) else []

    for key, value in source.items():
        if key not in report:
            report[key] = value

    return report
