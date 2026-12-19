"""M3.4 — the concern detector: label space, multi-label rule, governance, and
the SkinDisNet refusal.

Four properties carry the module, and each is pinned here because each has a
plausible-looking version that is wrong:

1. **A mock never names a concern.** It returns uniform scores over the eight
   codes and `UNCERTAIN`. A mock that returned a confident "Acne" would read as a
   measurement, and everything downstream — suitability, recommendations, routines
   — would consume it as one.

2. **There is no status meaning "no concerns".** A photograph that shows no
   visible acne does not mean the person has none. So an empty detection is
   `UNCERTAIN`, never a clear-skin finding, and the type has no such status to
   return. This is the one rule in the module whose violation would be a claim
   about somebody's skin rather than a bug.

3. **Multi-label is decided per label, and the margin rule does not apply.** With
   several concerns legitimately present at once, a small gap between two labels
   is evidence that both are there, not evidence of ambiguity. A margin guard
   would suppress the second of two real findings, so each label is measured
   against its own floor and nothing else.

4. **A SkinDisNet condition classifier is refused, not reinterpreted.** The
   roadmap says to reuse it "where suitable"; the class mapping at the top of
   `ai/inference/concerns.py` records why it is not suitable anywhere. An
   artifact whose classes are the six condition codes is refused by the loader.

Nothing here needs a checkpoint: every refusal is decided before the torch import
except the ones that need the import to reach, and those are not reached.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from ai.inference.concerns import (
    ANSWERABLE_CODES,
    MAP_CODES,
    MOCK_MESSAGE,
    NO_CONCERN_MESSAGE,
    ConcernCode,
    ConcernResult,
    ConcernUncertainty,
    TorchConcernPredictor,
    _confidence,
    _detected,
)

CLASS_MAP = Path("config/concern_map.json")

EVALUATED_METADATA = {
    "evaluation_status": "EVALUATED",
    "model_name": "Skin concern detector",
    "version": "test-1",
    "architecture": "efficientnet_b0",
    "classes": list(MAP_CODES),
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

# The six SkinDisNet condition codes. They are what the existing model can
# answer, and they are what the loader must refuse here.
SKINDISNET_CLASSES = ["AD", "CD", "EC", "SC", "SD", "TC"]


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


def test_the_answerable_codes_are_the_questionnaires_own_vocabulary() -> None:
    """The eight codes, unchanged and in the same order as the onboarding chips.

    A self-reported concern and a detected one must be the same word, or a
    recommendation engine has to translate between two vocabularies that mean the
    same thing. The order matters too: `config/concern_map.json` is written in
    the questionnaire's order and the tuple is derived from the `Literal`, so
    both stay aligned with what the user saw.
    """
    assert ANSWERABLE_CODES == (
        "ACNE",
        "PIGMENTATION",
        "REDNESS",
        "DARK_CIRCLES",
        "WRINKLES",
        "PORES",
        "TEXTURE",
        "DRYNESS",
    )


def test_the_map_on_disk_matches_the_answerable_codes() -> None:
    """Every code has a label, or the API would return a bare code to a reader."""
    on_disk = json.loads(CLASS_MAP.read_text(encoding="utf-8"))
    assert set(on_disk) == set(MAP_CODES)
    assert set(on_disk) == set(ANSWERABLE_CODES)
    for code in ANSWERABLE_CODES:
        assert on_disk[code].strip()


def test_no_answerable_code_is_a_skindisnet_condition_code() -> None:
    """The reuse question, answered by the data rather than by the roadmap's hope.

    `manifests/skindisnet_manifest.csv` carries six single-label condition codes
    and no cosmetic-concern label in any of its 36 columns. The intersection with
    the eight concern codes is empty, so no mapping exists to document.
    """
    assert not set(ANSWERABLE_CODES) & set(SKINDISNET_CLASSES)


def test_the_result_schema_cannot_carry_a_condition_code() -> None:
    """Structural, not conventional.

    `concerns` is a closed Literal, so a response cannot carry `EC` dressed as a
    cosmetic concern even if a future predictor tried to set it — validation
    rejects it before it reaches a client. Renaming a diagnosis to a cosmetic
    label would be a claim, not a mapping.
    """
    from pydantic import ValidationError

    base = {
        "status": "SUCCESS",
        "result_source": "model",
        "model_version": "v",
        "message": "m",
    }
    for code in ANSWERABLE_CODES:
        assert ConcernResult(**base, concerns=[code]).concerns == [code]

    for wrong in ("EC", "acne", "Acne", "", "ACNE ", "SENSITIVE"):
        with pytest.raises(ValidationError):
            ConcernResult(**base, concerns=[wrong])


def test_the_answerable_codes_are_derived_from_the_literal() -> None:
    """Widening the Literal widens the tuple, and nothing else can.

    A hand-written tuple beside the Literal would drift: a code added to one and
    not the other would either be unreachable or silently missing from the mock's
    scores.
    """
    assert ANSWERABLE_CODES == ConcernCode.__args__
    assert len(set(ANSWERABLE_CODES)) == len(ANSWERABLE_CODES)


def test_there_is_no_status_meaning_no_concerns() -> None:
    """The rule that would be a claim about somebody's skin rather than a bug.

    An absent concern is not a clear-skin finding: a photo that shows no visible
    acne does not mean the person has none. So the type has no status that reads
    as "clear" — an empty detection is `UNCERTAIN`, which is what happened.
    """
    from typing import get_args

    from ai.inference.concerns import ConcernStatus

    statuses = set(get_args(ConcernStatus))
    assert statuses == {"SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR"}
    for candidate in ("NONE", "CLEAR", "NO_CONCERNS", "HEALTHY", "NORMAL"):
        assert candidate not in statuses


# --- the mock -----------------------------------------------------------------


def test_the_mock_names_no_concern_and_says_it_is_not_a_measurement() -> None:
    from ai.inference.concerns import MockConcernPredictor

    result = MockConcernPredictor().predict(b"development")
    assert result.status == "UNCERTAIN"
    assert result.result_source == "mock"
    assert result.concerns == []
    assert result.confidence_category == "LOW"
    assert "not a measurement" in result.message
    assert result.message == MOCK_MESSAGE


def test_the_mock_scores_are_uniform_over_exactly_the_answerable_codes() -> None:
    """Uniform, so the multi-label path is exercised with a realistic shape.

    A mock that returned a peaked distribution would let a caller see a `SUCCESS`
    for a result nobody measured, and every downstream consumer would treat the
    mock's peak as the model's.
    """
    from ai.inference.concerns import MockConcernPredictor

    scores = MockConcernPredictor().predict(b"x").scores
    assert set(scores) == set(ANSWERABLE_CODES)
    assert len(set(scores.values())) == 1, scores
    # Uniform over eight, so no label reaches the 0.50 floor and the mock cannot
    # produce a detection by accident when the floor is retuned downwards.
    assert max(scores.values()) < ConcernUncertainty().minimum_label_score


# --- the loader refuses before it imports torch --------------------------------


def test_a_missing_artifact_fails_safe() -> None:
    predictor = TorchConcernPredictor(
        Path("missing/model.pt"), Path("missing/model_metadata.json"), CLASS_MAP
    )
    result = predictor.predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert result.result_source == "none"
    assert result.concerns == []
    assert result.scores == {}


def test_metadata_without_an_evaluation_status_is_refused(tmp_path: Path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, {"architecture": "efficientnet_b0"})
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_metadata_with_a_null_evaluation_status_is_refused(tmp_path: Path) -> None:
    """An omitted key is the one case in which the artifact certainly was not
    evaluated, and an earlier version read that as though it had been."""
    checkpoint, metadata_path = _artifact(
        tmp_path, dict(EVALUATED_METADATA, evaluation_status=None)
    )
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not completed evaluation" in result.message


def test_unreadable_metadata_fails_safe(tmp_path: Path) -> None:
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"x")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("{ not json", encoding="utf-8")
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"


def test_metadata_that_is_not_an_object_is_refused_not_crashed(tmp_path: Path) -> None:
    """A refusal, not a 500.

    The condition classifier's loader parsed metadata inside a `try` that caught
    only JSON errors and then called `.get` on the result, so an array raised
    `AttributeError` out of `__init__`. Both loaders read the same
    `governance.read_metadata`, which handles it.
    """
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"x")
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("[1, 2, 3]", encoding="utf-8")
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "not a JSON object" in result.message


def test_an_evaluated_artifact_that_fails_the_gate_is_refused(tmp_path: Path) -> None:
    """`EVALUATED` says the run finished; it does not say it was good enough.

    The shipped gate is entirely placeholders, so this refuses — which is what
    makes "no real result in this repository" true by default rather than by
    review.
    """
    checkpoint, metadata_path = _artifact(tmp_path, EVALUATED_METADATA)
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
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
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert "release gate" in result.message


# --- a condition classifier is refused, not reinterpreted ---------------------


@pytest.mark.parametrize(
    "classes",
    [
        SKINDISNET_CLASSES,
        ["AD", "CD", "EC", "SC", "SD"],
        ["ACNE", "REDNESS"],
        [],
        "ACNE",
        None,
    ],
)
def test_an_artifact_whose_classes_are_not_the_eight_concerns_is_refused(
    tmp_path: Path, monkeypatch, classes
) -> None:
    """Refused, not reinterpreted, and the first case is the roadmap's question.

    M3.4 says to reuse SkinDisNet "where suitable". A six-output condition head
    cannot answer eight cosmetic concerns, and renaming `EC` to `TEXTURE` would
    be a claim that an eczema photograph is an uneven-texture photograph — false,
    and a diagnosis hidden behind a cosmetic label. So the loader refuses, and
    this test pins the first case specifically.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    metadata = dict(EVALUATED_METADATA, classes=classes, metrics=STRONG_METRICS)
    checkpoint, metadata_path = _artifact(tmp_path, metadata)
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert "classes do not match" in result.message


def test_an_artifact_with_the_eight_classes_passes_governance_and_reaches_torch(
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
    result = TorchConcernPredictor(checkpoint, metadata_path, CLASS_MAP).predict(b"x")

    assert "release gate" not in result.message
    assert "not completed evaluation" not in result.message
    assert "classes do not match" not in result.message


# --- the multi-label decision, as a function ----------------------------------


def test_the_thresholds_are_not_presented_as_a_measurement() -> None:
    """Four numbers next to a model name read as though somebody measured them.

    Nobody did: no concern model exists to calibrate against. The class docstring
    says so, and this asserts the docstring keeps saying it, because a reader who
    saw the numbers would reasonably assume evidence.
    """
    assert "not" in ConcernUncertainty.__doc__.lower()
    assert "evidence" in ConcernUncertainty.__doc__.lower()
    assert "calibrat" in ConcernUncertainty.__doc__.lower()


def test_a_label_below_the_floor_is_not_named() -> None:
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    assert _detected({"ACNE": 0.49}, uncertainty) == []


def test_a_label_exactly_at_the_floor_is_named() -> None:
    """`>=`, not `>`.

    The floor is a floor. A label sitting exactly on it cleared it, and a `>`
    here would make the boundary untestable — the one value that distinguishes the
    two operators.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    assert _detected({"ACNE": 0.50}, uncertainty) == ["ACNE"]


def test_two_concerns_both_clear_and_both_are_named() -> None:
    """The multi-label property, and the reason the margin rule does not apply.

    A margin guard would suppress the second of two real findings: acne at 0.55
    and redness at 0.54 is a small gap, and in a single-label problem a small gap
    means the model cannot tell. Here it means both are present, which is the
    normal state of a face.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    detected = _detected({"ACNE": 0.55, "REDNESS": 0.54}, uncertainty)
    assert set(detected) == {"ACNE", "REDNESS"}
    # Ordered by score, so the stronger finding leads.
    assert detected == ["ACNE", "REDNESS"]


def test_the_stronger_finding_leads_regardless_of_dict_order() -> None:
    """Deterministic, and not by accident of insertion order.

    Two calls with the same scores must produce the same list, or a page that
    renders the list twice would show two different orders and a reader would
    think something changed.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    assert _detected({"REDNESS": 0.54, "ACNE": 0.55}, uncertainty) == ["ACNE", "REDNESS"]
    assert _detected({"ACNE": 0.55, "REDNESS": 0.54}, uncertainty) == ["ACNE", "REDNESS"]


def test_ties_are_broken_by_code_not_by_insertion_order() -> None:
    """Equal scores have no natural order, so the code decides.

    Without this a tie would be resolved by dict order, which is insertion order
    for a dict built from a model's output — and a reader would see two
    different lists from the same scores.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    assert _detected({"PORES": 0.60, "ACNE": 0.60}, uncertainty) == ["ACNE", "PORES"]
    assert _detected({"ACNE": 0.60, "PORES": 0.60}, uncertainty) == ["ACNE", "PORES"]


def test_the_count_is_capped_and_the_strongest_survive() -> None:
    """A photo just above every floor must not produce eight labels.

    A reader treats a long list as a stronger finding than a short one, so the cap
    keeps the strongest rather than the first few.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50, maximum_concerns=3)
    scores = {code: 0.90 - index * 0.01 for index, code in enumerate(ANSWERABLE_CODES)}
    detected = _detected(scores, uncertainty)

    assert len(detected) == 3
    assert detected == ["ACNE", "PIGMENTATION", "REDNESS"]


def test_the_cap_is_the_configured_one_and_not_a_hardcoded_three() -> None:
    """Pinned, because a hardcoded cap would silently ignore the config."""
    scores = {code: 0.90 for code in ANSWERABLE_CODES}
    assert len(_detected(scores, ConcernUncertainty(maximum_concerns=1))) == 1
    assert len(_detected(scores, ConcernUncertainty(maximum_concerns=8))) == 8


def test_no_scores_at_all_detect_nothing() -> None:
    """An empty distribution is not a clear-skin finding either."""
    assert _detected({}, ConcernUncertainty()) == []


def test_a_code_that_is_not_answerable_is_dropped_not_returned() -> None:
    """A condition code in the scores must not reach the response.

    The closed Literal on `ConcernResult.concerns` would reject it at
    construction, so returning it would turn the whole answer into a 500 rather
    than a shorter list. The filter is here rather than only in the schema.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    assert _detected({"EC": 0.99, "ACNE": 0.60}, uncertainty) == ["ACNE"]
    assert _detected({"EC": 0.99}, uncertainty) == []


def test_an_inherited_key_is_not_treated_as_a_concern() -> None:
    """`"constructor"` and `"toString"` are not concern codes.

    A `dict.get` against a plain membership test would not reach
    `Object.prototype` here, but an `in` check or a set built from `dir()` would,
    and the failure mode is a nonsense label on a person's skin.
    """
    uncertainty = ConcernUncertainty(minimum_label_score=0.50)
    for key in ("constructor", "toString", "__class__", "hasOwnProperty"):
        assert _detected({key: 0.99}, uncertainty) == []


def test_the_confidence_category_follows_the_top_score() -> None:
    uncertainty = ConcernUncertainty()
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

    def sigmoid(self, _logits):
        return [_Row(self._probabilities)]


def _stubbed_predictor(probabilities, uncertainty: ConcernUncertainty | None = None):
    """A predictor past the loader, with the three things `predict` calls into faked.

    Constructed without `_load`, because `_load` is where every artifact in this
    repository is refused. What is under test is the decision — name concerns,
    withhold them, or report an error — not the arithmetic torch performs.
    """
    predictor = TorchConcernPredictor.__new__(TorchConcernPredictor)
    predictor.uncertainty = uncertainty or ConcernUncertainty()
    predictor._load_error = None
    predictor._temperature = 1.0
    predictor._model_name = "Skin concern detector"
    predictor._model_version = "test-1"
    predictor._model = lambda _tensor: _Logits(probabilities)
    predictor._transform = lambda _image: _FakeTensor()
    predictor._image_type = _FakeImageModule
    predictor._torch = _FakeTorch(probabilities)
    return predictor


def test_a_confident_model_result_names_its_concerns() -> None:
    """The multi-label positive case: two concerns, one photo, one result.

    Scores that do not sum to 1, because a sigmoid head's outputs do not — and a
    test that assumed they did would be testing the wrong model of the problem.
    """
    probabilities = [0.91, 0.04, 0.88, 0.03, 0.02, 0.01, 0.02, 0.03]
    result = _stubbed_predictor(probabilities).predict(b"x")

    assert result.status == "SUCCESS"
    assert result.result_source == "model"
    assert result.concerns == ["ACNE", "REDNESS"]
    assert result.confidence_category == "HIGH"
    assert set(result.scores) == set(ANSWERABLE_CODES)


def test_a_model_that_finds_nothing_is_uncertain_not_clear() -> None:
    """The rule that would be a claim about somebody's skin.

    Every label is below the floor. The status is `UNCERTAIN` and `concerns` is
    empty — there is no status that reads as "clear", and the message says the
    photo did not support a confident answer *either way*, because the other
    reading is the one this capability must never assert.
    """
    probabilities = [0.2] * len(ANSWERABLE_CODES)
    result = _stubbed_predictor(probabilities).predict(b"x")

    assert result.status == "UNCERTAIN"
    assert result.result_source == "model"
    assert result.concerns == []
    assert result.message == NO_CONCERN_MESSAGE
    assert "not the same as finding none" in result.message
    # The scores still travel, so a reader can see what the model saw.
    assert set(result.scores) == set(ANSWERABLE_CODES)


def test_a_model_that_cannot_process_the_image_reports_an_error_not_a_concern() -> None:
    """An error is an error, not an absence.

    Returning `UNCERTAIN` here would let a failure read as "the model looked and
    found nothing", which is a different fact and the one a reader is most likely
    to believe.
    """
    predictor = _stubbed_predictor([0.9] * len(ANSWERABLE_CODES))

    def explode(_image):
        raise ValueError("cannot decode")

    predictor._transform = explode
    result = predictor.predict(b"x")

    assert result.status == "PROCESSING_ERROR"
    assert result.result_source == "none"
    assert result.concerns == []
    assert result.scores == {}
    assert "could not process" in result.message


def test_the_head_is_sigmoid_not_softmax() -> None:
    """The stub records which one was called, and it must be sigmoid.

    A softmax would make the eight concerns compete for one unit of probability,
    so a photo with acne and visible pores would report each as weaker because
    the other exists. That is the wrong model of a face.
    """
    class RecordingTorch(_FakeTorch):
        def __init__(self, probabilities):
            super().__init__(probabilities)
            self.calls: list[str] = []

        def sigmoid(self, logits):
            self.calls.append("sigmoid")
            return super().sigmoid(logits)

        def softmax(self, *args, **kwargs):  # pragma: no cover - must not run
            self.calls.append("softmax")
            raise AssertionError("a multi-label head must not use softmax")

    predictor = _stubbed_predictor([0.6] * len(ANSWERABLE_CODES))
    recording = RecordingTorch([0.6] * len(ANSWERABLE_CODES))
    predictor._torch = recording
    predictor.predict(b"x")

    assert recording.calls == ["sigmoid"]
