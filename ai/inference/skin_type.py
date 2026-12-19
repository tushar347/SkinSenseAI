"""The M3.3 skin-type classifier: oily, dry, combination, normal, sensitive.

What this module is, stated plainly: **the interface, the governance, and a mock.
No trained artifact exists**, and none can be activated in this repository at
all, because every threshold in `config/eval_gates.yaml` is `null` and the gate
treats an unset threshold as "not chosen" rather than "no minimum". So a real
result is unreachable here by construction, which is the same guarantee M3 makes
for scans.

Three decisions are the substance of this module, and each one has a failure mode
it is built to avoid:

**1. Abstention is the default, not the fallback.** The roadmap asks for
"calibrated confidence and abstention ('not sure — answer the questionnaire')".
A five-way skin-type guess from one photo is a weak signal, and a wrong one
drives product recommendations that do not suit the person. So the class
`SkinTypePredictor` returns is `UNCERTAIN` whenever the top score or the top-two
margin is below threshold — which includes *every* mock result, because a mock
has no evidence behind it. A mock that returned a confident "Oily" would be the
one thing that makes the whole module worse than having no module: it would read
as a measurement.

**2. `SENSITIVE` is never emitted.** It is not a label a photograph can support.
Sensitivity is a history of reactions — stinging, redness, flushing after a
product — and a photo shows none of that. If the label existed in the output
space, a model would eventually assign it, and a user would read "your skin is
sensitive" as something the app saw in their face. The label space here is
therefore four classes, the map on disk has five so the questionnaire's
vocabulary stays in one place, and the refusal is structural: `predict` cannot
return a code that is not in `SkinTypeResult`'s `Literal`, and `SENSITIVE` is
not in it.

**3. The loader refuses before it imports torch.** The API image ships without
torch, and an artifact that has not been evaluated must say why it was refused
rather than fail with `No module named 'torch'`. The governance checks are
`ai/inference/governance.py`, shared with the condition classifier so the two
cannot drift.

The questionnaire is the honest route to a skin type, and the abstention message
says so. That is the product answer to "how do I find out my skin type": ask.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ai.inference.governance import read_metadata
from ai.inference.preprocessing import build_eval_transform

# The label space a photograph may answer. `SENSITIVE` is deliberately absent —
# see the module docstring. A reader of this file cannot add it without changing
# this Literal, and a test pins the absence.
SkinTypeCode = Literal["OILY", "DRY", "COMBINATION", "NORMAL"]

# Every code in `config/skin_type_map.json`, including the one this module will
# not emit. The service checks the artifact's classes against the map, so a
# model trained on the five-label questionnaire vocabulary is *refused* rather
# than silently reinterpreted: a model whose head has five outputs cannot answer
# four classes, and pretending otherwise would map its `SENSITIVE` logit onto
# nothing.
MAP_CODES = ("OILY", "DRY", "COMBINATION", "NORMAL", "SENSITIVE")

# Derived from `SkinTypeCode` rather than written out, so the two cannot drift:
# adding a class to the Literal adds it here, and adding one here without
# widening the Literal is a type error at every call site that indexes by code.
ANSWERABLE_CODES: tuple[SkinTypeCode, ...] = SkinTypeCode.__args__  # type: ignore[attr-defined]

ABSTAIN_MESSAGE = (
    "A photo cannot tell us your skin type reliably. Answer the skin-type "
    "questionnaire instead — how your skin feels a few hours after washing is "
    "a better signal than how it looks."
)

MOCK_MESSAGE = (
    "Development-only mock result. No skin-type model has been evaluated, so "
    "this is not a measurement of your skin."
)

UNAVAILABLE_MESSAGE = "No approved skin-type model can serve, so there is no result to read."


class SkinTypeResult(BaseModel):
    """One skin-type answer, before it becomes an API response.

    `status` and `result_source` are separate on purpose. A mock answers
    `UNCERTAIN`, and so does a real model that is not confident enough — but only
    the second is a measurement. Collapsing them would make the mock look like a
    cautious model, which is precisely the confusion M3 forbids.
    """

    status: Literal["SUCCESS", "UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR"]
    result_source: Literal["model", "mock", "none"]
    model_version: str
    model_name: str = "Skin type classifier"
    predicted_class: SkinTypeCode | None = None
    scores: dict[str, float] = Field(default_factory=dict)
    confidence_category: Literal["LOW", "MODERATE", "HIGH"] = "LOW"
    message: str


class SkinTypeUncertainty(BaseModel):
    """Abstention thresholds.

    The defaults are the same shape as the condition classifier's, and they are
    **not** evidence: no skin-type model exists to calibrate them against, so
    these are a starting shape for a future calibration run, not a measurement.
    That is why nothing in this repository can serve a result with them.
    """

    minimum_top_score: float = 0.60
    minimum_margin: float = 0.15
    moderate_top_score: float = 0.75
    high_top_score: float = 0.90


class BaseSkinTypePredictor(ABC):
    @abstractmethod
    def predict(self, image_bytes: bytes) -> SkinTypeResult:
        raise NotImplementedError


def _confidence(top_score: float, uncertainty: SkinTypeUncertainty) -> str:
    if top_score >= uncertainty.high_top_score:
        return "HIGH"
    if top_score >= uncertainty.moderate_top_score:
        return "MODERATE"
    return "LOW"


def _abstains(scores: dict[str, float], uncertainty: SkinTypeUncertainty) -> bool:
    """Whether these scores are too weak to name a class.

    A module-level function rather than logic inline in `predict`, because
    `predict` is unreachable without torch: no artifact in this repository can
    pass the release gate, so every call returns `MODEL_UNAVAILABLE` before it
    reaches the abstention rule. Inline, the rule that decides whether a real
    answer is allowed to exist would have no test at all — the thresholds would
    be four numbers nothing exercises.

    **Both** conditions matter, and this is why. A top score alone is not enough:
    a model 0.42 sure of oily and 0.41 sure of dry has a high top score and no
    information. The margin is what catches that.
    """
    ordered = sorted(scores.values(), reverse=True)
    top_score = ordered[0] if ordered else 0.0
    margin = top_score - (ordered[1] if len(ordered) > 1 else 0.0)
    return top_score < uncertainty.minimum_top_score or margin < uncertainty.minimum_margin


class MockSkinTypePredictor(BaseSkinTypePredictor):
    """A development mock that answers "I do not know" and says why.

    Uniform scores over the four photograph-answerable classes, so a caller
    exercising the confidence and abstention path gets a realistic shape — and
    `UNCERTAIN`, so nothing downstream can mistake it for a measurement. It
    invents no class: the whole point of a mock here is that it cannot tell the
    reader anything about their skin.
    """

    def __init__(self, model_version: str = "development-mock", uncertainty: SkinTypeUncertainty | None = None):
        self.model_version = model_version
        self.uncertainty = uncertainty or SkinTypeUncertainty()

    def predict(self, image_bytes: bytes) -> SkinTypeResult:
        scores = {code: round(1.0 / len(ANSWERABLE_CODES), 6) for code in ANSWERABLE_CODES}
        return SkinTypeResult(
            status="UNCERTAIN",
            result_source="mock",
            model_version=self.model_version,
            scores=scores,
            confidence_category="LOW",
            message=MOCK_MESSAGE,
        )


class TorchSkinTypePredictor(BaseSkinTypePredictor):
    """The real loader. In this repository it can never serve.

    Every refusal it can produce is decided before `import torch`: the artifact
    must exist, its metadata must be an object, its `evaluation_status` must be
    `EVALUATED`, and its metrics must clear `config/eval_gates.yaml`. The class
    list must be exactly the four photograph-answerable codes, so a
    five-output head — the questionnaire vocabulary — is refused rather than
    reinterpreted.
    """

    def __init__(
        self,
        model_path: Path,
        metadata_path: Path,
        class_map_path: Path,
        uncertainty: SkinTypeUncertainty | None = None,
    ):
        self.model_path = model_path
        self.metadata_path = metadata_path
        self.class_map = json.loads(class_map_path.read_text(encoding="utf-8"))
        self.uncertainty = uncertainty or SkinTypeUncertainty()
        self._model = None
        self._transform = None
        self._load_error: str | None = None
        self._temperature = 1.0
        self._model_name = "Skin type classifier"
        self._model_version = "unavailable"
        self._load()

    @property
    def _answerable(self) -> tuple[str, ...]:
        return ANSWERABLE_CODES

    def _load(self) -> None:
        if not self.model_path.is_file() or not self.metadata_path.is_file():
            self._load_error = "Approved skin-type checkpoint or metadata is missing."
            return

        # Governance first, and it must not depend on torch being installed.
        metadata, refusal = read_metadata(self.metadata_path)
        if refusal is not None or metadata is None:
            self._load_error = refusal or "Model metadata could not be read."
            return

        declared = metadata.get("classes")
        if not isinstance(declared, list) or set(declared) != set(self._answerable):
            self._load_error = (
                "The skin-type artifact's classes do not match the four classes a "
                "photograph can answer (SENSITIVE is excluded on purpose)."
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
            self._load_error = f"Skin-type model could not be loaded: {exc}"

    def predict(self, image_bytes: bytes) -> SkinTypeResult:
        if self._load_error or self._model is None:
            return SkinTypeResult(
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
                probabilities = self._torch.softmax(self._model(tensor) / self._temperature, dim=1)[0].tolist()
            codes = list(self._answerable)
            scores = {code: float(value) for code, value in zip(codes, probabilities)}
            top_score = max(scores.values(), default=0.0)
            if _abstains(scores, self.uncertainty):
                # Abstain. `predicted_class` stays None rather than carrying the
                # top code: a withheld class that still travels in the payload is
                # one `??` away from being rendered.
                return SkinTypeResult(
                    status="UNCERTAIN",
                    result_source="model",
                    model_version=self._model_version,
                    model_name=self._model_name,
                    scores=scores,
                    confidence_category=_confidence(top_score, self.uncertainty),
                    message=ABSTAIN_MESSAGE,
                )
            predicted = max(scores, key=scores.get)
            return SkinTypeResult(
                status="SUCCESS",
                result_source="model",
                model_version=self._model_version,
                model_name=self._model_name,
                predicted_class=predicted,  # type: ignore[arg-type]
                scores=scores,
                confidence_category=_confidence(top_score, self.uncertainty),
                message="The model produced a skin-type result.",
            )
        except Exception as exc:
            return SkinTypeResult(
                status="PROCESSING_ERROR",
                result_source="none",
                model_version=self._model_version,
                model_name=self._model_name,
                confidence_category="LOW",
                message=f"The skin-type model could not process this image: {exc}",
            )


__all__ = [
    "ABSTAIN_MESSAGE",
    "ANSWERABLE_CODES",
    "MAP_CODES",
    "MOCK_MESSAGE",
    "SkinTypeCode",
    "SkinTypeResult",
    "SkinTypeUncertainty",
    "UNAVAILABLE_MESSAGE",
    "BaseSkinTypePredictor",
    "MockSkinTypePredictor",
    "TorchSkinTypePredictor",
    "_abstains",
    "_confidence",
]
