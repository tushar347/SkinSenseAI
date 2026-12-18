from pathlib import Path

from ai.inference.predictor import BaseSkinPredictor, MockSkinPredictor, TorchSkinPredictor
from ai.inference.schemas import PredictionResult, UncertaintyConfig
from backend.app.core.config import get_settings


def build_predictor() -> BaseSkinPredictor:
    settings = get_settings()
    class_map = Path("config/class_map.json")
    if settings.ai_model_path:
        model_path = Path(settings.ai_model_path)
        metadata_path = model_path.with_name("model_metadata.json")
        return TorchSkinPredictor(model_path, metadata_path, class_map)
    if settings.app_env == "development" and settings.dev_mock_ai:
        return MockSkinPredictor(class_map, settings.ai_model_version, UncertaintyConfig())
    return TorchSkinPredictor(Path("models/missing/model.pt"), Path("models/missing/model_metadata.json"), class_map)


def predict(image_bytes: bytes) -> PredictionResult:
    return build_predictor().predict(image_bytes)