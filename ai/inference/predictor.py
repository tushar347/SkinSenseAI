import json
from abc import ABC, abstractmethod
from pathlib import Path

from ai.evaluation.gate import evaluate as evaluate_gate
from ai.inference.preprocessing import build_eval_transform
from ai.inference.schemas import PredictionResult, UncertaintyConfig


class BaseSkinPredictor(ABC):
    @abstractmethod
    def predict(self, image_bytes: bytes) -> PredictionResult:
        raise NotImplementedError


class MockSkinPredictor(BaseSkinPredictor):
    def __init__(self, class_map_path: Path, model_version: str = "development-mock", uncertainty: UncertaintyConfig | None = None):
        self.class_map = json.loads(class_map_path.read_text(encoding="utf-8"))
        self.model_version = model_version
        self.uncertainty = uncertainty or UncertaintyConfig()

    def predict(self, image_bytes: bytes) -> PredictionResult:
        scores = {code: 1.0 / len(self.class_map) for code in self.class_map}
        return PredictionResult(status="UNCERTAIN", model_version=self.model_version, is_mock=True, scores=scores, confidence_category="LOW", message="Development-only mock result. Model has not yet been evaluated.")


class TorchSkinPredictor(BaseSkinPredictor):
    def __init__(self, model_path: Path, metadata_path: Path, class_map_path: Path, uncertainty: UncertaintyConfig | None = None):
        self.model_path = model_path
        self.metadata_path = metadata_path
        self.class_map = json.loads(class_map_path.read_text(encoding="utf-8"))
        self.uncertainty = uncertainty or UncertaintyConfig()
        self._model = None
        self._transform = None
        self._load_error: str | None = None
        self._temperature = 1.0
        self._model_name = "SkinDisNet classifier"
        self._load()

    def _load(self) -> None:
        if not self.model_path.is_file() or not self.metadata_path.is_file():
            self._load_error = "Approved model checkpoint or metadata is missing."
            return

        # The governance checks come before the torch import on purpose: they
        # must not depend on the research dependencies being installed, and a
        # checkpoint that is not allowed to serve should say so rather than
        # failing on `No module named 'torch'`.
        try:
            metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self._load_error = f"Model metadata could not be read: {exc}"
            return
        # `None` used to be accepted here, so a metadata file that omitted the
        # key entirely loaded as though it had been evaluated — the one case in
        # which the artifact has certainly not been.
        if metadata.get("evaluation_status") != "EVALUATED":
            self._load_error = "The model artifact has not completed evaluation."
            return
        # The artifact's own metrics must clear the release gate. Activation
        # enforces this as well, but a checkpoint served through AI_MODEL_PATH
        # never passes through that route and would answer `is_mock: false`.
        decision = evaluate_gate(metadata.get("metrics"))
        if not decision.passed:
            self._load_error = "The model artifact does not pass the release gate: " + "; ".join(decision.reasons)
            return

        try:
            import torch
            from PIL import Image
            from torchvision import models

            metadata_classes = set(metadata.get("classes", []))
            if metadata_classes and metadata_classes != set(self.class_map):
                self._load_error = "Model classes do not match config/class_map.json."
                return
            self._model_name = metadata.get("model_name", self._model_name)
            calibration_path = self.metadata_path.with_name("calibration_metadata.json")
            if calibration_path.is_file():
                calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
                self._temperature = max(float(calibration.get("temperature", 1.0)), 1e-3)
            architecture = metadata.get("architecture", "efficientnet_b0")
            constructors = {"resnet50": models.resnet50, "efficientnet_b0": models.efficientnet_b0, "convnext_tiny": models.convnext_tiny}
            if architecture not in constructors:
                self._load_error = f"Unsupported architecture: {architecture}"
                return
            self._model = constructors[architecture](weights=None)
            if architecture == "resnet50":
                self._model.fc = torch.nn.Linear(self._model.fc.in_features, len(self.class_map))
            elif architecture == "efficientnet_b0":
                self._model.classifier[1] = torch.nn.Linear(self._model.classifier[1].in_features, len(self.class_map))
            else:
                self._model.classifier[2] = torch.nn.Linear(self._model.classifier[2].in_features, len(self.class_map))
            checkpoint = torch.load(self.model_path, map_location="cpu")
            self._model.load_state_dict(checkpoint.get("model", checkpoint), strict=True)
            self._model.eval()
            image_size = tuple(metadata.get("image_size", [224, 224]))
            # Shared with training so the two paths cannot drift apart.
            self._transform = build_eval_transform(image_size)
            self._image_type = Image
            self._torch = torch
            self._model_version = metadata.get("version", "unversioned")
        except Exception as exc:
            self._load_error = f"Model could not be loaded: {exc}"

    def predict(self, image_bytes: bytes) -> PredictionResult:
        if self._load_error or self._model is None:
            return PredictionResult(status="MODEL_UNAVAILABLE", model_version="unavailable", model_name=self._model_name, is_mock=False, confidence_category="LOW", message=self._load_error or "Approved model is unavailable.")
        try:
            from io import BytesIO
            image = self._image_type.open(BytesIO(image_bytes)).convert("RGB")
            tensor = self._transform(image).unsqueeze(0)
            with self._torch.no_grad():
                probabilities = self._torch.softmax(self._model(tensor) / self._temperature, dim=1)[0].tolist()
            codes = list(self.class_map)
            scores = dict(zip(codes, [float(value) for value in probabilities]))
            predicted_class = max(scores, key=scores.get) if scores else None
            ordered = sorted(scores.values(), reverse=True)
            top_score = ordered[0] if ordered else 0.0
            margin = top_score - (ordered[1] if len(ordered) > 1 else 0.0)
            if top_score < self.uncertainty.minimum_top_score or margin < self.uncertainty.minimum_margin:
                status = "UNCERTAIN"
            else:
                status = "SUCCESS"
            category = "HIGH" if top_score >= self.uncertainty.high_top_score else "MODERATE" if top_score >= self.uncertainty.moderate_top_score else "LOW"
            return PredictionResult(status=status, model_version=self._model_version, model_name=self._model_name, is_mock=False, predicted_class=predicted_class, scores=scores, confidence_category=category, message="The model produced a screening result." if status == "SUCCESS" else "The model could not produce a reliable screening result.")
        except Exception as exc:
            return PredictionResult(status="PROCESSING_ERROR", model_version=getattr(self, "_model_version", "unknown"), model_name=self._model_name, is_mock=False, confidence_category="LOW", message=f"The screening model could not process this image: {exc}")