"""M3.3 — the skin-type classifier: interface, abstention, governance, and the
`SENSITIVE` refusal.

Three properties carry the module, and each is pinned here because each has a
plausible-looking version that is wrong:

1. **A mock never answers with a class.** It returns uniform scores over the four
   photograph-answerable codes and `UNCERTAIN`. A mock that returned a confident
   "Oily" would be the one thing that makes this capability worse than not
   having it — it would read as a measurement, and everything downstream
   (suitability, recommendations, routines) would consume it as one.

2. **`SENSITIVE` cannot be produced.** Sensitivity is a history of reactions and
   a photograph shows none of it. The refusal is structural rather than a
   convention: the code is not in `SkinTypeResult.predicted_class`'s `Literal`,
   not in `ANSWERABLE_CODES`, and an artifact whose classes include it is
   *refused* rather than reinterpreted — a five-output head cannot answer four
   classes, and mapping its `SENSITIVE` logit onto nothing would silently
   renormalise the other four.

3. **The loader refuses before it imports torch.** The API image ships without
   it, so an unevaluated artifact must say why it was refused rather than fail
   with `No module named 'torch'`. `test_the_governance_checks_run_without_torch`
   proves the ordering rather than assuming it.

Nothing here needs a checkpoint: every refusal is decided before the torch import
except the ones that need the import to reach, and those are not reached.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from ai.inference.skin_type import (
    ABSTAIN_MESSAGE,
    ANSWERABLE_CODES,
    MAP_CODES,
    MOCK_MESSAGE,
    SkinTypeCode,
    SkinTypeResult,
    SkinTypeUncertainty,
    TorchSkinTypePredictor,
    _abstains,
    _confidence,
)

CLASS_MAP = Path("config/skin_type_map.json")

EVALUATED_METADATA = {
    "evaluation_status": "EVALUATED",
    "model_name": "Skin type classifier",
    "version": "test-1",
    "architecture": "efficientnet_b0",
    "classes": ["OILY", "DRY", "COMBINATION", "NORMAL"],
    "image_size": [224, 224],
    "metrics": {"macro_f1": 0.9},
}

OWNED_GATE = {
    "version": 1,
    "status": "ACTIVE",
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

STRONG_METRICS = {
    "macro_f1": 0.86,
    "balanced_accuracy": 0.88,
    "weighted_f1": 0.89,
    "expected_calibration_error": 0.04,
    "abstention_rate": 0.08,
    "per_skin_tone": {"III": {"macro_f1": 0.84}, "IV": {"macro_f1": 0.82}},
    "per_lighting": {"daylight": {"macro_f1": 0.85}},
}


def _artifact(tmp_path: Path, metadata: dict) -> tuple[Path, Path]:
    """A checkpoint-shaped file and its metadata.

    The loader only needs them to exist before it gets as far as the governance
    checks, which is exactly what these tests are about.
    """
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"not-a-real-checkpoint")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return checkpoint, metadata_path


# --- the label space ----------------------------------------------------------


def test_the_answerable_codes_exclude_sensitive() -> None:
    """A photograph cannot support a sensitivity claim.

    Sensitivity is a history of reactions — stinging, redness, flushing after a
    product — and none of that is visible in a photo. If the label were in the
    output space a model would eventually assign it and a user would read "your
    skin is sensitive" as something the app saw in their face.
    """
    assert "SENSITIVE" not in ANSWERABLE_CODES
    assert set(ANSWERABLE_CODES) == {"OILY", "DRY", "COMBINATION", "NORMAL"}


def test_the_map_on_disk_keeps_the_questionnaire_vocabulary() -> None:
    """The five-code map is the questionnaire's vocabulary, not the model's.

    It carries `SENSITIVE` because the onboarding question offers it and the
    labels live in one place. The classifier's output space is narrower than the
    map on purpose, and the two are checked against each other rather than
    assumed to agree.
    """
    on_disk = json.loads(CLASS_MAP.read_text(encoding="utf-8"))
    assert set(on_disk) == set(MAP_CODES)
    assert set(ANSWERABLE_CODES) < set(MAP_CODES)
    # Every answerable code has a label, or the API would return a bare code.
    for code in ANSWERABLE_CODES:
        assert on_disk[code].strip()


def test_the_result_schema_cannot_carry_sensitive() -> None:
    """Structural, not conventional.

    `predicted_class` is a closed Literal, so a response cannot carry `SENSITIVE`
    even if a future predictor tried to set it — validation rejects it before it
    reaches a client.
    """
    from pydantic import ValidationError

    base = {
        "status": "SUCCESS",
        "result_source": "model",
        "model_version": "v",
        "message": "m",
    }
    for code in ANSWERABLE_CODES:
        assert SkinTypeResult(**base, predicted_class=code).predicted_class == code

    for wrong in ("SENSITIVE", "oily", "Oily", "", "NORMAL "):
        with pytest.raises(ValidationError):
            SkinTypeResult(**base, predicted_class=wrong)


def test_the_answerable_codes_are_derived_from_the_literal() -> None:
    """Widening the Literal widens the tuple, and nothing else can.

    A hand-written tuple beside the Literal would drift: a class added to one and
    not the other would either be unreachable or silently missing from the mock's
    scores.
    """
    assert ANSWERABLE_CODES == SkinTypeCode.__args__
    assert len(set(ANSWERABLE_CODES)) == len(ANSWERABLE_CODES)


# --- the mock -----------------------------------------------------------------


def test_the_mock_abstains_and_says_it_is_not_a_measurement() -> None:
    from ai.inference.skin_type import MockSkinTypePredictor

    result = MockSkinTypePredictor().predict(b"development")
    assert result.status == "UNCERTAIN"
    assert result.result_source == "mock"
    assert result.predicted_class is None
    assert result.confidence_category == "LOW"
    assert "not a measurement" in result.message
    assert result.message == MOCK_MESSAGE


def test_the_mock_scores_are_uniform_over_exactly_the_answerable_codes() -> None:
    """Uniform, so the confidence path is exercised with a realistic shape.

    A mock that returned a peaked distribution would let a caller see a
    `SUCCESS` for a result nobody measured, and every downstream consumer would
    treat the mock's peak as the model's.
    """
    from ai.inference.skin_type import MockSkinTypePredictor

    scores = MockSkinTypePredictor().predict(b"x").scores
    assert set(scores) == set(ANSWERABLE_CODES)
    assert len(set(scores.values())) == 1, scores
    assert sum(scores.values()) == pytest.approx(1.0)


def test_the_mock_never_answers_sensitive() -> None:
    from ai.inference.skin_type import MockSkinTypePredictor

    assert "SENSITIVE" not in MockSkinTypePredictor().predict(b"x").scores


# --- the loader refuses before it imports torch --------------------------------


def test_a_missing_artifact_fails_safe() -> None:
    predictor = TorchSkinTypePredictor(
        Path("missing/model.pt"), Path("missing/model_metadata.json"), CLASS_MAP
    )
    result = predictor.predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert result.result_source == "none"
    assert result.predicted_class is None
    assert result.scores == {}


def test_metadata_without_an_evaluation_status_is_refused(tmp_path: Path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, {"architecture": "efficientnet_b0"})
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_metadata_with_a_null_evaluation_status_is_refused(tmp_path: Path) -> None:
    """`None` used to be accepted, so an omitted key read as though evaluated."""
    checkpoint, metadata_path = _artifact(
        tmp_path, dict(EVALUATED_METADATA, evaluation_status=None)
    )
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_unreadable_metadata_fails_safe(tmp_path: Path) -> None:
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"x")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("{ not json", encoding="utf-8")
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"


def test_metadata_that_is_not_an_object_is_refused_not_crashed(tmp_path: Path) -> None:
    """A refusal, not a 500.

    The condition classifier's loader parsed metadata inside a `try` that caught
    only JSON errors and then called `.get` on the result, so a metadata file
    containing an array raised `AttributeError` out of `__init__`. Both loaders
    now read the same `governance.read_metadata`, which handles it.
    """
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"x")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("[1, 2, 3]", encoding="utf-8")
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not a JSON object" in result.message


def test_an_evaluated_artifact_that_fails_the_gate_is_refused(tmp_path: Path) -> None:
    """`EVALUATED` says the run finished; it does not say it was good enough.

    The shipped gate is entirely placeholders, so this refuses — which is what
    makes "no real result in this repository" true by default rather than by
    review.
    """
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "release gate" in result.message
    assert result.result_source == "none"


def test_the_governance_checks_run_without_torch(tmp_path: Path, monkeypatch) -> None:
    """The API image ships no torch.

    A refused artifact must say why it was refused, not fail with
    `No module named 'torch'`. This proves the ordering rather than assuming it.
    """
    import builtins

    real_import = builtins.__import__

    def no_torch(name, *args, **kwargs):
        if name == "torch" or name.startswith("torch."):
            raise ImportError("No module named 'torch'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_torch)
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert "release gate" in result.message


# --- the class list is refused, not reinterpreted -----------------------------


@pytest.mark.parametrize(
    "classes",
    [
        ["OILY", "DRY", "COMBINATION", "NORMAL", "SENSITIVE"],
        ["OILY", "DRY", "COMBINATION"],
        [],
        "OILY",
        None,
    ],
)
def test_an_artifact_whose_classes_are_not_the_four_answerable_codes_is_refused(
    tmp_path: Path, monkeypatch, classes
) -> None:
    """Refused, not reinterpreted.

    A five-output head trained on the questionnaire vocabulary cannot answer four
    classes. Mapping its `SENSITIVE` logit onto nothing would silently
    renormalise the other four, so the loader refuses instead.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    metadata = dict(
        EVALUATED_METADATA, classes=classes, metrics=STRONG_METRICS
    )
    checkpoint, metadata_path = _artifact(tmp_path, metadata)
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "classes do not match" in result.message


def test_an_artifact_with_the_four_classes_passes_governance_and_reaches_torch(
    tmp_path: Path, monkeypatch
) -> None:
    """The checks must not be so eager that nothing can ever load.

    With an owner-configured gate and metrics that clear it, the loader gets as
    far as importing torch — which is where it stops here, because the checkpoint
    on disk is not a real one.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    metadata = dict(EVALUATED_METADATA, metrics=STRONG_METRICS)
    checkpoint, metadata_path = _artifact(tmp_path, metadata)
    result = TorchSkinTypePredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")

    assert "release gate" not in result.message
    assert "not completed evaluation" not in result.message
    assert "classes do not match" not in result.message


# --- abstention ---------------------------------------------------------------


def test_the_abstention_message_points_at_the_questionnaire() -> None:
    """The roadmap's wording: "not sure — answer the questionnaire".

    The questionnaire is the honest route to a skin type, so the abstention must
    name it. A message that only said "no result" would leave the user with
    nothing to do.
    """
    assert "questionnaire" in ABSTAIN_MESSAGE
    assert "photo" in ABSTAIN_MESSAGE.lower()


def test_the_uncertainty_thresholds_are_the_shape_the_roadmap_asks_for() -> None:
    """Both a top-score floor and a top-two margin.

    A top score alone is not enough: a model that is 0.42 sure of oily and 0.41
    sure of dry has a high top score and no information, which is what the margin
    check exists to catch.
    """
    uncertainty = SkinTypeUncertainty()
    assert uncertainty.minimum_top_score > 0.5
    assert uncertainty.minimum_margin > 0.0
    assert uncertainty.high_top_score > uncertainty.moderate_top_score > uncertainty.minimum_top_score


def test_the_thresholds_are_not_presented_as_a_measurement() -> None:
    """No artifact exists to calibrate them against.

    The docstring says so, and this test says so, because a reader who saw four
    numbers next to a model name would reasonably assume somebody measured them.
    """
    source = SkinTypeUncertainty.__doc__ or ""
    assert "no skin-type model exists to calibrate them against" in source
    assert "not a measurement" in source


# --- the abstention rule itself ------------------------------------------------
#
# `TorchSkinTypePredictor.predict` cannot reach its own decision in this
# repository: no artifact clears the release gate, so every call returns
# `MODEL_UNAVAILABLE` first. The rule that decides whether a real answer is
# allowed to exist is therefore tested directly, as a function, and the branch
# that consumes it is tested against a stubbed model below.


def test_a_top_score_below_the_floor_abstains() -> None:
    uncertainty = SkinTypeUncertainty()
    assert _abstains({"OILY": 0.55, "DRY": 0.20, "COMBINATION": 0.15, "NORMAL": 0.10}, uncertainty) is True


def test_a_top_score_exactly_at_the_floor_is_not_below_it() -> None:
    """`<`, not `<=`.

    A floor that refused a score equal to it would make the threshold mean
    "strictly better than", which is not what the model card says it means.
    """
    uncertainty = SkinTypeUncertainty()
    scores = {"OILY": 0.60, "DRY": 0.20, "COMBINATION": 0.12, "NORMAL": 0.08}
    assert scores["OILY"] == uncertainty.minimum_top_score
    assert _abstains(scores, uncertainty) is False


def test_a_narrow_margin_abstains_even_when_the_top_score_clears_the_floor() -> None:
    """The margin guard, with the floor lowered so that the margin is what decides.

    Under the shipped defaults this case is caught by the floor instead (see the
    next test), so the guard is exercised against thresholds an owner might
    choose. A model 0.42 sure of oily and 0.41 sure of dry has a high top score
    and no information, and dropping the margin check would let it answer.
    """
    uncertainty = SkinTypeUncertainty(minimum_top_score=0.30, minimum_margin=0.15)
    assert _abstains({"OILY": 0.42, "DRY": 0.41, "COMBINATION": 0.10, "NORMAL": 0.07}, uncertainty) is True
    # The same top score with a decisive margin answers, so what refused the line
    # above was the margin and not the top score.
    assert _abstains({"OILY": 0.42, "DRY": 0.20, "COMBINATION": 0.20, "NORMAL": 0.18}, uncertainty) is False


def test_under_the_shipped_thresholds_the_margin_guard_cannot_fire() -> None:
    """A fact about the numbers, pinned so that a recalibration notices it.

    For scores that sum to 1 the runner-up is at most `1 - top`, so the margin is
    at least `2 * top - 1`. Any score that clears the floor therefore has a
    margin of at least `2 * minimum_top_score - 1` — 0.20 with the shipped
    defaults, which is already above the 0.15 the guard asks for. The margin
    condition is dormant: it becomes the deciding rule only if an owner lowers
    the floor below `(1 + minimum_margin) / 2`, or if a caller passes scores that
    do not sum to 1.

    This assertion is expected to fail after such a recalibration. That is the
    point: the failure says the guard has become live, and the test above is the
    one that covers it.
    """
    uncertainty = SkinTypeUncertainty()
    assert 2 * uncertainty.minimum_top_score - 1 >= uncertainty.minimum_margin


def test_no_scores_at_all_abstain() -> None:
    """Fail closed.

    An empty score dict has no top score, and reading one would be an
    `IndexError` out of `predict` rather than a refusal.
    """
    assert _abstains({}, SkinTypeUncertainty()) is True


def test_a_missing_runner_up_is_measured_against_zero() -> None:
    """One class, no competitor: the margin is the whole score, not a crash.

    The loader can never produce this — an artifact must declare exactly the four
    answerable classes — but `_abstains` is a module-level function that takes
    whatever it is handed, so the branch is pinned rather than assumed.
    """
    uncertainty = SkinTypeUncertainty(minimum_top_score=0.30, minimum_margin=0.15)
    assert _abstains({"OILY": 0.40}, uncertainty) is False
    assert _abstains({"OILY": 0.10}, uncertainty) is True


def test_the_confidence_category_follows_the_top_score() -> None:
    uncertainty = SkinTypeUncertainty()
    assert _confidence(0.99, uncertainty) == "HIGH"
    assert _confidence(uncertainty.high_top_score, uncertainty) == "HIGH"
    assert _confidence(uncertainty.high_top_score - 1e-9, uncertainty) == "MODERATE"
    assert _confidence(uncertainty.moderate_top_score, uncertainty) == "MODERATE"
    assert _confidence(uncertainty.moderate_top_score - 1e-9, uncertainty) == "LOW"
    assert _confidence(0.0, uncertainty) == "LOW"


# --- the branch `predict` can never reach here ---------------------------------


class _Row:
    def __init__(self, values):
        self._values = list(values)

    def tolist(self):
        return list(self._values)


class _Logits:
    def __init__(self, values):
        self._values = list(values)

    def __truediv__(self, _temperature):
        # The real torch divides the logits by the calibration temperature here.
        # The stub does not, because the temperature is not the branch under test
        # and no artifact exists to calibrate one against.
        return self


class _FakeTensor:
    def unsqueeze(self, _dim):
        return self


class _FakeImage:
    def convert(self, _mode):
        return self


class _FakeImageModule:
    @staticmethod
    def open(_stream):
        return _FakeImage()


class _FakeTorch:
    def __init__(self, probabilities):
        self._probabilities = list(probabilities)

    def no_grad(self):
        return contextlib.nullcontext()

    def softmax(self, _logits, dim=1):
        assert dim == 1
        return [_Row(self._probabilities)]


def _stubbed_predictor(probabilities, uncertainty: SkinTypeUncertainty | None = None):
    """A predictor past the loader, with the three things `predict` calls into faked.

    Constructed without `_load`, because `_load` is where every artifact in this
    repository is refused. What is under test is the decision — name a class,
    abstain, or report an error — not the arithmetic torch performs.
    """
    predictor = TorchSkinTypePredictor.__new__(TorchSkinTypePredictor)
    predictor.uncertainty = uncertainty or SkinTypeUncertainty()
    predictor._load_error = None
    predictor._temperature = 1.0
    predictor._model_name = "Skin type classifier"
    predictor._model_version = "test-1"
    predictor._model = lambda _tensor: _Logits(probabilities)
    predictor._transform = lambda _image: _FakeTensor()
    predictor._image_type = _FakeImageModule
    predictor._torch = _FakeTorch(probabilities)
    return predictor


def test_a_confident_model_result_names_its_class() -> None:
    result = _stubbed_predictor([0.92, 0.04, 0.03, 0.01]).predict(b"x")
    assert result.status == "SUCCESS"
    assert result.result_source == "model"
    assert result.predicted_class == "OILY"
    assert result.confidence_category == "HIGH"
    assert result.model_version == "test-1"
    assert set(result.scores) == set(ANSWERABLE_CODES)


def test_an_abstaining_model_withholds_the_class_it_would_have_named() -> None:
    """A withheld class must not travel in the payload.

    A result that says `UNCERTAIN` and still carries `predicted_class` is one
    `??` away from being rendered, so the branch that abstains has to leave it
    unset even though the scores are returned for display.
    """
    result = _stubbed_predictor([0.42, 0.41, 0.10, 0.07]).predict(b"x")
    assert result.status == "UNCERTAIN"
    assert result.result_source == "model"
    assert result.predicted_class is None
    assert result.message == ABSTAIN_MESSAGE
    assert result.scores["OILY"] == pytest.approx(0.42)
    assert result.confidence_category == "LOW"


def test_a_model_that_cannot_process_the_image_reports_an_error_not_a_class() -> None:
    def _broken(_image):
        raise ValueError("not an image")

    predictor = _stubbed_predictor([0.92, 0.04, 0.03, 0.01])
    predictor._transform = _broken
    result = predictor.predict(b"x")
    assert result.status == "PROCESSING_ERROR"
    assert result.result_source == "none"
    assert result.predicted_class is None
    assert result.scores == {}
    assert result.confidence_category == "LOW"
    assert "not an image" in result.message
