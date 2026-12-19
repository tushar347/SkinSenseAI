"""Training and inference must preprocess images identically.

If resize, normalization or class order drift apart, a checkpoint is silently
evaluated on inputs it never saw and every reported metric is meaningless.
These tests pin the contract that `ai/inference/preprocessing.py` exists to hold.
"""

import inspect
import json
from pathlib import Path

import pytest

from ai.inference.preprocessing import (
    DEFAULT_IMAGE_SIZE,
    IMAGENET_MEAN,
    IMAGENET_NORMALIZE,
    IMAGENET_STD,
    build_eval_transform,
    build_train_transform,
)

ROOT = Path(__file__).resolve().parents[1]


def test_imagenet_constants_are_the_expected_values():
    assert IMAGENET_MEAN == (0.485, 0.456, 0.406)
    assert IMAGENET_STD == (0.229, 0.224, 0.225)
    assert IMAGENET_NORMALIZE == (IMAGENET_MEAN, IMAGENET_STD)
    assert DEFAULT_IMAGE_SIZE == (224, 224)


def test_eval_and_train_transforms_share_resize_and_normalization():
    """The stochastic training extras must not change resize or normalization."""
    eval_steps = list(build_eval_transform().transforms)
    train_steps = list(build_train_transform().transforms)

    def names(steps):
        return [type(step).__name__ for step in steps]

    assert names(eval_steps) == ["Resize", "ToTensor", "Normalize"]
    assert names(train_steps) == [
        "Resize",
        "RandomHorizontalFlip",
        "RandomRotation",
        "ToTensor",
        "Normalize",
    ]

    # Resize and Normalize must be identical objects in configuration.
    assert eval_steps[0].size == train_steps[0].size
    assert tuple(eval_steps[-1].mean) == tuple(train_steps[-1].mean) == IMAGENET_MEAN
    assert tuple(eval_steps[-1].std) == tuple(train_steps[-1].std) == IMAGENET_STD


def test_eval_transform_produces_the_expected_tensor_shape_and_range():
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    from PIL import Image

    image = Image.new("RGB", (64, 48), (200, 100, 50))
    tensor = build_eval_transform()(image)
    assert tensor.shape == (3, 224, 224)
    assert tensor.dtype == torch.float32


def test_predictor_uses_the_shared_eval_transform():
    """The Torch predictor must not define its own transform pipeline."""
    from ai.inference import predictor

    source = inspect.getsource(predictor.TorchSkinPredictor._load)
    assert "build_eval_transform" in source
    assert "transforms.Compose" not in source
    assert "transforms.Normalize" not in source


def test_training_script_uses_the_shared_transforms():
    from ai.training import train

    source = inspect.getsource(train.main)
    assert "build_train_transform" in source
    assert "build_eval_transform" in source
    assert "transforms.Compose" not in source


def test_class_order_matches_config_class_map():
    """Inference maps probabilities onto class_map order; training must agree."""
    class_map = json.loads((ROOT / "config" / "class_map.json").read_text(encoding="utf-8"))
    expected = ["AD", "CD", "EC", "SC", "SD", "TC"]
    assert list(class_map) == expected

    # The training script validates materialized folders against this map, so a
    # folder order that disagrees would raise before training starts.
    from ai.training.train import validate_class_map

    validate_class_map(expected, ROOT)
    with pytest.raises(ValueError):
        validate_class_map(["AD", "CD"], ROOT)


def test_predictor_scores_follow_class_map_order():
    from ai.inference.predictor import MockSkinPredictor

    result = MockSkinPredictor(ROOT / "config" / "class_map.json").predict(b"x")
    assert list(result.scores) == ["AD", "CD", "EC", "SC", "SD", "TC"]
