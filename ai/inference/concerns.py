"""The M3.4 concern detector: eight cosmetic concerns, multi-label, or nothing.

What this module is, stated plainly: **the interface, the governance, the
multi-label decision rule and a mock. No trained artifact exists**, and none can
be activated in this repository, because every threshold in
`config/eval_gates.yaml` is `null` and the gate treats an unset threshold as
"not chosen" rather than "no minimum". So a real result is unreachable here by
construction, exactly as for scans and for skin type.

## The roadmap's "reuse SkinDisNet where suitable" is not possible, and this was
measured rather than assumed

M3.4 says "Reuse the existing SkinDisNet model where suitable and document the
class mapping." The mapping is documented below, and documenting it is the whole
of what reuse can mean:

| SkinDisNet class | What it is | Any of the eight concerns? |
|---|---|---|
| `AD` Atopic Dermatitis | a diagnosed inflammatory condition | no |
| `CD` Contact Dermatitis | a diagnosed inflammatory condition | no |
| `EC` Eczema | a diagnosed inflammatory condition | no |
| `SC` Scabies | a diagnosed infestation | no |
| `SD` Seborrheic Dermatitis | a diagnosed inflammatory condition | no |
| `TC` Tinea Corporis | a diagnosed fungal infection | no |

Measured on `manifests/skindisnet_manifest.csv` (13,680 rows, 36 columns):
**zero rows carry a cosmetic-concern label** — no column mentions acne,
pigmentation, wrinkles, pores, dark circles, texture, dryness or redness, and
the intersection between the six SkinDisNet codes and the eight concern codes is
**empty**. Three further properties rule out a mechanical reuse:

1. **SkinDisNet is single-label; this capability is multi-label.** No row's
   `class_code` contains a separator of any kind, so the dataset encodes exactly
   one class per image. A model trained on it produces one distribution over six
   mutually exclusive conditions, and "acne and redness both present" is not a
   thing it can represent.
2. **SkinDisNet's classes are diagnoses, and the product principle forbids
   diagnosing.** Renaming `EC` to `TEXTURE` would not be a mapping; it would be
   a claim that an eczema photograph is an uneven-texture photograph, which is
   false and would put a diagnosis behind a cosmetic label.
3. **The licence is CC BY-NC 4.0 on every row** — `commercial_training_allowed`
   is `0` for all 13,680. A concern detector trained on it could not ship
   commercially, and this is a commercial product.

So this module does not pretend the existing model answers a different question.
It defines the capability, refuses any artifact whose classes are the six
condition codes rather than the eight concern codes, and answers
`MODEL_UNAVAILABLE` — the honest state.

## What a concern is, and what this must never say

The eight codes are the onboarding questionnaire's own vocabulary
(`frontend/app/onboarding/page.tsx`), unchanged and in the same order, so a
self-reported concern and a detected one are the same word. They are
**observations about the appearance of skin**, not diagnoses and not judgements.

Two rules follow, and both are structural rather than conventions:

* **An absent concern is not a clear-skin finding.** A photo that shows no
  visible acne does not mean the person has none; it means the photograph did
  not show any. So the result can name concerns, or say that none could be
  identified with confidence, but it can never carry a "no concerns" or
  "healthy" status — there is no such status in the type.
* **Multi-label is a different decision from multi-class, and the difference is
  the margin rule.** For a single-label classifier the top-two margin is what
  catches a near-tie, because exactly one class must win. Here several concerns
  can legitimately be present at once, so a small margin between two labels is
  **evidence that both are present, not evidence of ambiguity**. Applying the
  skin-type margin guard here would suppress the second of two real findings.
  Each label is therefore decided on its own score against its own floor, and
  the count of emitted labels is capped so a noisy photo cannot produce a wall
  of labels.

The abstention thresholds are a starting shape, not a measurement. No concern
model exists to calibrate them against; `ConcernUncertainty`'s docstring says so
and a test pins it, because a reader who saw numbers next to a model name would
reasonably assume somebody had measured them.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ai.inference.governance import read_metadata
from ai.inference.preprocessing import build_eval_transform

# The eight cosmetic concerns a photograph may be asked about. A closed
# `Literal`, so a response cannot carry a code that is not here — and, in
# particular, cannot carry a SkinDisNet condition code dressed as a concern.
ConcernCode = Literal[
    "ACNE",
    "PIGMENTATION",
    "REDNESS",
    "DARK_CIRCLES",
    "WRINKLES",
    "PORES",
    "TEXTURE",
    "DRYNESS",
]

# Derived from `ConcernCode` rather than written out beside it, so the two cannot
# drift: adding a code to the Literal adds it here, and adding one here without
# widening the Literal is a type error at every call site that indexes by code.
ANSWERABLE_CODES: tuple[ConcernCode, ...] = ConcernCode.__args__  # type: ignore[attr-defined]

# Every code in `config/concern_map.json`. The service checks an artifact's
# declared classes against the map on disk, so a model whose classes are the six
# SkinDisNet condition codes is refused rather than silently reinterpreted.
MAP_CODES: tuple[str, ...] = (
    "ACNE",
    "PIGMENTATION",
    "REDNESS",
    "DARK_CIRCLES",
    "WRINKLES",
    "PORES",
    "TEXTURE",
    "DRYNESS",
)

# `NONE_DETECTED` is deliberately not a status. The absence of a visible concern
# in one photograph is not a finding about the person's skin, and a status that
# read as "clear" would be the one thing this capability must never assert.
ConcernStatus = Literal[
    "SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR"
]

ABSTAIN_MESSAGE = (
    "No concern could be identified with enough confidence to name. A photo "
    "shows only what is visible in that photo — it cannot rule a concern in or "
    "out, so this is not a statement that your skin is clear."
)

# A distinct message for the case where the model ran and no label cleared its
# floor. It is not the same fact as the abstention above — there the model had
# no opinion; here it had one and it was weak — and conflating the two would
# tell a reader the model looked and found nothing, which is not what happened.
NO_CONCERN_MESSAGE = (
    "The model did not identify any concern clearly enough to name. That is not "
    "the same as finding none: it means the photo did not support a confident "
    "answer either way."
)

MOCK_MESSAGE = (
    "Development-only mock result. No concern-detection model has been "
    "evaluated, so this is not a measurement of your skin."
)

UNAVAILABLE_MESSAGE = "No approved concern-detection model can serve, so there is no result to read."


class ConcernResult(BaseModel):
    """One concern-detection answer, before it becomes an API response.

    `status` and `result_source` are separate on purpose. A mock answers
    `UNCERTAIN`, and so does a real model that is not confident enough — but only
    the second is a measurement. Collapsing them would make the mock look like a
    cautious model, which is precisely the confusion M3 forbids.

    `concerns` is empty on every status other than `SUCCESS`, and `SUCCESS` means
    at least one concern was named. There is no status meaning "no concerns",
    and `scores` is carried on an abstention so the reader can see what the model
    saw without being handed a label.
    """

    status: ConcernStatus
    result_source: Literal["model", "mock", "none"]
    model_version: str
    model_name: str = "Skin concern detector"
    concerns: list[ConcernCode] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"
    message: str


class ConcernUncertainty(BaseModel):
    """Per-label abstention thresholds.

    The defaults are **not** evidence: no concern model exists to calibrate them
    against, so they are a starting shape for a future calibration run, not a
    measurement. That is why nothing in this repository can serve a result with
    them.

    `minimum_label_score` is a **per-label** floor, because multi-label means
    each concern is its own decision — a person can have acne and visible pores
    at once, and one of them being weak says nothing about the other. There is
    deliberately no margin threshold: with several concerns legitimately present
    at the same time, a small gap between two labels is evidence that both are
    there, not evidence of ambiguity, and a margin guard would suppress the
    second of two real findings.

    `maximum_concerns` bounds how many labels one photo may produce. Without it a
    noisy image just above every floor would return a wall of labels, and a
    reader treats a long list as a stronger finding than a short one.
    """

    minimum_label_score: float = 0.50
    moderate_top_score: float = 0.75
    high_top_score: float = 0.90
    maximum_concerns: int = 3


class BaseConcernPredictor(ABC):
    @abstractmethod
    def predict(self, image_bytes: bytes) -> ConcernResult:
        raise NotImplementedError


def _confidence(top_score: float, uncertainty: ConcernUncertainty) -> str:
    if top_score >= uncertainty.high_top_score:
        return "HIGH"
    if top_score >= uncertainty.moderate_top_score:
        return "MODERATE"
    return "LOW"


def _detected(scores: dict[str, float], uncertainty: ConcernUncertainty) -> list[ConcernCode]:
    """The concerns these scores support, or an empty list.

    A module-level function rather than logic inline in `predict`, for the reason
    `_abstains` is one in the skin-type module: `predict` is unreachable without
    torch, because no artifact in this repository can pass the release gate, so
    every call returns `MODEL_UNAVAILABLE` before it reaches this rule. Inline,
    the rule deciding whether a claim about someone's skin may exist would have
    no test at all.

    Three properties, and each one is load-bearing:

    * **Only codes in `ANSWERABLE_CODES` can be emitted.** A score dict carrying
      an unexpected key — a condition code, a typo, a code added on the server
      and not here — is dropped rather than returned, because the closed
      `Literal` on `ConcernResult.concerns` would reject it at construction and
      the whole answer would become a 500 instead of a shorter list.
    * **Each label is decided alone.** A concern clears the floor or it does not;
      no label is suppressed because another scored higher. This is the
      difference from a multi-class decision and the reason the margin rule does
      not apply.
    * **The count is capped, and the cap keeps the strongest.** A photo just above
      every floor would otherwise produce eight labels, and a reader reads a long
      list as a stronger finding than a short one. Ties are broken by code, not by
      dict order, so the same scores always produce the same list.
    """
    candidates = [
        (code, score)
        for code, score in scores.items()
        if code in ANSWERABLE_CODES and score >= uncertainty.minimum_label_score
    ]
    # Descending score, then ascending code so the result is deterministic.
    candidates.sort(key=lambda item: (-item[1], item[0]))
    return [code for code, _ in candidates[: uncertainty.maximum_concerns]]


class MockConcernPredictor(BaseConcernPredictor):
    """A development mock that answers "I do not know" and says why.

    Uniform scores over the eight concerns, so a caller exercising the
    multi-label and abstention path gets a realistic shape — and `UNCERTAIN`, so
    nothing downstream can mistake it for a measurement. It invents no concern:
    the point of a mock here is that it cannot tell the reader anything about
    their skin.
    """

    def __init__(self, model_version: str = "development-mock", uncertainty: ConcernUncertainty | None = None):
        self.model_version = model_version
        self.uncertainty = uncertainty or ConcernUncertainty()

    def predict(self, image_bytes: bytes) -> ConcernResult:
        scores = {code: round(1.0 / len(ANSWERABLE_CODES), 6) for code in ANSWERABLE_CODES}
        return ConcernResult(
            status="UNCERTAIN",
            result_source="mock",
            model_version=self.model_version,
            scores=scores,
            confidence_category="LOW",
            message=MOCK_MESSAGE,
        )


class TorchConcernPredictor(BaseConcernPredictor):
    """The real loader. In this repository it can never serve.

    Every refusal is decided before `import torch`: the artifact must exist, its
    metadata must be an object, its `evaluation_status` must be `EVALUATED`, its
    metrics must clear `config/eval_gates.yaml`, and its classes must be exactly
    the eight concern codes — so the SkinDisNet condition classifier is refused
    rather than reinterpreted.

    The head is **multi-label**: probabilities are independent per label, so the
    loader builds a `Sigmoid` head rather than the `Softmax` the single-label
    classifiers use. A softmax would make the eight concerns compete, which is
    the wrong model of the problem — a person can have acne and visible pores at
    once, and forcing them to sum to 1 would make each finding weaker because the
    other exists.
    """

    def __init__(
        self,
        model_path: Path,
        metadata_path: Path,
        class_map_path: Path,
        uncertainty: ConcernUncertainty | None = None,
    ):
        self.model_path = model_path
        self.metadata_path = metadata_path
        self.class_map = json.loads(class_map_path.read_text(encoding="utf-8"))
        self.uncertainty = uncertainty or ConcernUncertainty()
        self._model = None
        self._transform = None
        self._load_error: str | None = None
        self._temperature = 1.0
        self._model_name = "Skin concern detector"
        self._model_version = "unavailable"
        self._load()

    @property
    def _answerable(self) -> tuple[str, ...]:
        return ANSWERABLE_CODES

    def _load(self) -> None:
        if not self.model_path.is_file() or not self.metadata_path.is_file():
            self._load_error = "Approved concern-detection checkpoint or metadata is missing."
            return

        # Governance first, and it must not depend on torch being installed.
        metadata, refusal = read_metadata(self.metadata_path)
        if refusal is not None or metadata is None:
            self._load_error = refusal or "Model metadata could not be read."
            return

        declared = metadata.get("classes")
        if not isinstance(declared, list) or set(declared) != set(self._answerable):
            self._load_error = (
                "The concern artifact's classes do not match the eight cosmetic "
                "concerns a photograph may be asked about. A condition classifier "
                "cannot answer this capability and is refused rather than "
                "reinterpreted."
            )
            return

        try:
            import torch
            from PIL import Image
            from torchvision import models

            self._model_name = metadata.get("model_name", self._model_name)
            calibration_path = self.metadata_path.with_name("calibration_metadata.json")
            if calibration_path.is_file():
                calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
                self._temperature = max(float(calibration.get("temperature", 1.0)), 1e-3)
            architecture = metadata.get("architecture", "efficientnet_b0")
            constructors = {
                "resnet50": models.resnet50,
                "efficientnet_b0": models.efficientnet_b0,
                "convnext_tiny": models.convnext_tiny,
            }
            if architecture not in constructors:
                self._load_error = f"Unsupported architecture: {architecture}"
                return
            model = constructors[architecture](weights=None)
            outputs = len(self._answerable)
            if architecture == "resnet50":
                model.fc = torch.nn.Linear(model.fc.in_features, outputs)
            elif architecture == "efficientnet_b0":
                model.classifier[1] = torch.nn.Linear(model.classifier[1].in_features, outputs)
            else:
                model.classifier[2] = torch.nn.Linear(model.classifier[2].in_features, outputs)
            checkpoint = torch.load(self.model_path, map_location="cpu")
            model.load_state_dict(checkpoint.get("model", checkpoint), strict=True)
            model.eval()
            self._model = model
            image_size = tuple(metadata.get("image_size", [224, 224]))
            # Shared with training so the two paths cannot drift apart.
            self._transform = build_eval_transform(image_size)
            self._image_type = Image
            self._torch = torch
            self._model_version = metadata.get("version", "unversioned")
        except Exception as exc:
            self._load_error = f"Concern-detection model could not be loaded: {exc}"

    def predict(self, image_bytes: bytes) -> ConcernResult:
        if self._load_error or self._model is None:
            return ConcernResult(
                status="MODEL_UNAVAILABLE",
                result_source="none",
                model_version="unavailable",
                model_name=self._model_name,
                confidence_category="LOW",
                message=self._load_error or UNAVAILABLE_MESSAGE,
            )
        try:
            from io import BytesIO

            image = self._image_type.open(BytesIO(image_bytes)).convert("RGB")
            tensor = self._transform(image).unsqueeze(0)
            with self._torch.no_grad():
                # Sigmoid, not softmax: the labels are independent, so forcing
                # them to sum to 1 would make each finding weaker because the
                # others exist.
                probabilities = self._torch.sigmoid(
                    self._model(tensor) / self._temperature
                )[0].tolist()
            codes = list(self._answerable)
            scores = {code: float(value) for code, value in zip(codes, probabilities)}
            detected = _detected(scores, self.uncertainty)
            top_score = max(scores.values(), default=0.0)
            if not detected:
                # `concerns` stays empty and the status is not a "clear" claim.
                # The message distinguishes the model having no opinion from
                # every label being weak, because those are different facts.
                return ConcernResult(
                    status="UNCERTAIN",
                    result_source="model",
                    model_version=self._model_version,
                    model_name=self._model_name,
                    scores=scores,
                    confidence_category=_confidence(top_score, self.uncertainty),
                    message=NO_CONCERN_MESSAGE,
                )
            return ConcernResult(
                status="SUCCESS",
                result_source="model",
                model_version=self._model_version,
                model_name=self._model_name,
                concerns=detected,
                scores=scores,
                confidence_category=_confidence(top_score, self.uncertainty),
                message="The model identified the visible concerns listed below.",
            )
        except Exception as exc:
            return ConcernResult(
                status="PROCESSING_ERROR",
                result_source="none",
                model_version=self._model_version,
                model_name=self._model_name,
                confidence_category="LOW",
                message=f"The concern-detection model could not process this image: {exc}",
            )


__all__ = [
    "ABSTAIN_MESSAGE",
    "ANSWERABLE_CODES",
    "MAP_CODES",
    "MOCK_MESSAGE",
    "NO_CONCERN_MESSAGE",
    "UNAVAILABLE_MESSAGE",
    "ConcernCode",
    "ConcernResult",
    "ConcernStatus",
    "ConcernUncertainty",
    "BaseConcernPredictor",
    "MockConcernPredictor",
    "TorchConcernPredictor",
    "_confidence",
    "_detected",
]
