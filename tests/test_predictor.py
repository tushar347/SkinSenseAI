from pathlib import Path

from ai.inference.predictor import MockSkinPredictor, TorchSkinPredictor


def test_mock_predictor_is_explicitly_uncertain() -> None:
    predictor = MockSkinPredictor(Path("config/class_map.json"))
    result = predictor.predict(b"development")
    assert result.is_mock is True
    assert result.status == "UNCERTAIN"
    assert result.confidence_category == "LOW"


def test_missing_torch_checkpoint_fails_safe() -> None:
    predictor = TorchSkinPredictor(Path("missing/model.pt"), Path("missing/model_metadata.json"), Path("config/class_map.json"))
    result = predictor.predict(b"development")
    assert result.is_mock is False
    assert result.status == "MODEL_UNAVAILABLE"