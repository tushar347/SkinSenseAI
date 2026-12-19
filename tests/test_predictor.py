from pathlib import Path

import pytest

from ai.inference.predictor import MockSkinPredictor, TorchSkinPredictor

CLASS_MAP = Path("config/class_map.json")

# A metadata file the loader would accept, were the gate configured to pass it.
EVALUATED_METADATA = {
    "evaluation_status": "EVALUATED",
    "model_name": "SkinDisNet classifier",
    "version": "test-1",
    "architecture": "efficientnet_b0",
    "classes": ["AD", "CD", "EC", "SC", "SD", "TC"],
    "image_size": [224, 224],
    "metrics": {"macro_f1": 0.9},
}


def _artifact(tmp_path: Path, metadata: dict) -> tuple[Path, Path]:
    """Write a checkpoint-shaped file and its metadata; the loader only needs
    them to exist before it gets as far as the governance checks."""
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"not-a-real-checkpoint")
    metadata_path = tmp_path / "model_metadata.json"
    import json

    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return checkpoint, metadata_path


def test_mock_predictor_is_explicitly_uncertain() -> None:
    predictor = MockSkinPredictor(CLASS_MAP)
    result = predictor.predict(b"development")
    assert result.is_mock is True
    assert result.status == "UNCERTAIN"
    assert result.confidence_category == "LOW"


def test_missing_torch_checkpoint_fails_safe() -> None:
    predictor = TorchSkinPredictor(Path("missing/model.pt"), Path("missing/model_metadata.json"), CLASS_MAP)
    result = predictor.predict(b"development")
    assert result.is_mock is False
    assert result.status == "MODEL_UNAVAILABLE"


# --- the loader must not load an artifact that has not been evaluated ----------
#
# `metadata.get("evaluation_status") not in (None, "EVALUATED")` used to accept
# `None`, so a metadata file that omitted the key entirely loaded as though it
# had been evaluated — the one case in which the artifact certainly has not been.
# These tests need no torch: the checks that matter run before the import.


def test_metadata_without_an_evaluation_status_is_refused(tmp_path: Path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, {"architecture": "efficientnet_b0"})
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_metadata_with_a_null_evaluation_status_is_refused(tmp_path: Path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, dict(EVALUATED_METADATA, evaluation_status=None))
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_metadata_with_an_unevaluated_status_is_refused(tmp_path: Path) -> None:
    checkpoint, metadata_path = _artifact(
        tmp_path, dict(EVALUATED_METADATA, evaluation_status="NOT_EVALUATED")
    )
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"


def test_an_evaluated_artifact_that_fails_the_gate_is_refused(tmp_path: Path) -> None:
    """`EVALUATED` says the run finished; it does not say the result was good
    enough to serve. The shipped gate is all placeholders, so this refuses."""
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "release gate" in result.message


def test_a_refused_artifact_never_answers_as_a_real_result(tmp_path: Path) -> None:
    """The point of the whole check: `is_mock` false with a usable result must
    not be reachable by a model that has not passed the gate."""
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.is_mock is False
    assert result.scores == {}
    assert result.predicted_class is None


def test_unreadable_metadata_fails_safe(tmp_path: Path) -> None:
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"x")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("{ not json", encoding="utf-8")
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"


def test_the_governance_checks_run_without_torch(tmp_path: Path, monkeypatch) -> None:
    """The API image ships no torch. A refused artifact must say why it was
    refused, not fail with `No module named 'torch'`."""
    import builtins

    real_import = builtins.__import__

    def no_torch(name, *args, **kwargs):
        if name == "torch" or name.startswith("torch."):
            raise ImportError("No module named 'torch'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_torch)
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert "release gate" in result.message


def test_an_artifact_that_passes_the_gate_reaches_the_torch_import(
    tmp_path: Path, monkeypatch
) -> None:
    """The checks must not be so eager that nothing can ever load.

    With an owner-configured gate and metrics that clear it, the loader gets as
    far as importing torch — which is where it stops here, because the
    checkpoint on disk is not a real one.
    """
    from ai.evaluation.gate import ACTIVE_STATUS

    monkeypatch.setattr(
        "ai.evaluation.gate.load_gate_config",
        lambda: {
            "version": 1,
            "status": ACTIVE_STATUS,
            "thresholds": {
                "macro_f1": 0.8,
                "balanced_accuracy": 0.8,
                "weighted_f1": 0.8,
                "max_expected_calibration_error": 0.1,
                "max_abstention_rate": 0.2,
                "min_per_skin_tone_macro_f1": 0.8,
                "min_per_lighting_macro_f1": 0.8,
            },
        },
    )
    metadata = dict(
        EVALUATED_METADATA,
        metrics={
            "macro_f1": 0.9,
            "balanced_accuracy": 0.9,
            "weighted_f1": 0.9,
            "expected_calibration_error": 0.01,
            "abstention_rate": 0.05,
            "per_skin_tone": {"IV": {"macro_f1": 0.88}},
            "per_lighting": {"daylight": {"macro_f1": 0.89}},
        },
    )
    checkpoint, metadata_path = _artifact(tmp_path, metadata)
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")

    # Past the gate; stopped by the fake checkpoint or a missing torch instead.
    assert "release gate" not in result.message
    assert "not completed evaluation" not in result.message


def test_the_shipped_gate_refuses_every_artifact(tmp_path: Path) -> None:
    """M3's rule, at the loader: no artifact can serve a real result while the
    thresholds are placeholders."""
    checkpoint, metadata_path = _artifact(
        tmp_path,
        dict(
            EVALUATED_METADATA,
            metrics={
                "macro_f1": 1.0,
                "balanced_accuracy": 1.0,
                "weighted_f1": 1.0,
                "expected_calibration_error": 0.0,
                "abstention_rate": 0.0,
                "per_skin_tone": {"IV": {"macro_f1": 1.0}},
                "per_lighting": {"daylight": {"macro_f1": 1.0}},
            },
        ),
    )
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "release gate" in result.message


@pytest.mark.parametrize("field", ["model.pt", "model_metadata.json"])
def test_a_missing_artifact_file_fails_safe(tmp_path: Path, field: str) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    target = checkpoint if field == "model.pt" else metadata_path
    target.unlink()
    result = TorchSkinPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
