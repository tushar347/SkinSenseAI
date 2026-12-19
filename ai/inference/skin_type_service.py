"""Which skin-type source may answer, and how it is cached.

The same four-step resolution the condition classifier uses, with one difference
that matters: **there is no `AI_MODEL_PATH` equivalent for skin type.** An
environment variable that pointed a second capability at an arbitrary file would
be an undeclared way to put an artifact into service, and the registry is the
only path that names a model, versions it, and audits it. So the order is
registry, then the development mock, then unavailable.

The registry lookup is **scoped to this capability's model name**, for the reason
`ai/inference/governance.py` records: an unscoped query returns whichever ACTIVE
row was written most recently, which after activating a skin-type model would
have made the *condition* predictor resolve to `unavailable` — one capability
switching the other off.

Both real paths must clear `config/eval_gates.yaml`, and the class list must be
exactly the four codes a photograph can answer. A refusal resolves to
`unavailable` rather than falling through to the mock: a configured artifact that
cannot serve must say so, not be quietly replaced by a development mock that
looks like an answer.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from ai.inference.governance import artifact_refusal, registry_active_model
from ai.inference.skin_type import (
    ANSWERABLE_CODES,
    BaseSkinTypePredictor,
    MockSkinTypePredictor,
    SkinTypeResult,
    SkinTypeUncertainty,
    TorchSkinTypePredictor,
)
from backend.app.core.config import get_settings

CLASS_MAP_PATH = Path("config/skin_type_map.json")

# The registry name this capability registers under. `activate_model` retires
# only same-named rows, so this is also what keeps two capabilities from
# retiring each other.
MODEL_NAME = "Skin type classifier"

_cache: dict[str, BaseSkinTypePredictor] = {}
_cache_lock = threading.Lock()


def _map_codes() -> set[str]:
    return set(json.loads(CLASS_MAP_PATH.read_text(encoding="utf-8")))


def resolve_skin_type_source() -> dict:
    """Describe which source will answer, without loading anything.

    `source` is one of `registry`, `mock`, `unavailable`.
    """
    settings = get_settings()

    registry = registry_active_model(MODEL_NAME)
    if registry is not None:
        checkpoint = Path(registry["checkpoint_path"])
        metadata = checkpoint.with_name("model_metadata.json")
        if not checkpoint.is_file() or not metadata.is_file():
            return {
                "source": "unavailable",
                "reason": "The active skin-type model is missing its checkpoint or metadata file.",
                "version": registry["version"],
            }
        declared = set(registry["class_map"])
        if declared and declared != _map_codes():
            return {
                "source": "unavailable",
                "reason": "The active skin-type model's class map does not match config/skin_type_map.json.",
                "version": registry["version"],
            }
        refusal = artifact_refusal(metadata)
        if refusal is not None:
            return {"source": "unavailable", "reason": refusal, "version": registry["version"]}
        return {
            "source": "registry",
            "checkpoint": checkpoint,
            "metadata": metadata,
            "version": registry["version"],
            "name": registry["name"],
        }

    if settings.app_env == "development" and settings.dev_mock_ai:
        return {"source": "mock", "version": settings.ai_model_version, "name": MODEL_NAME}

    return {"source": "unavailable", "reason": "No skin-type model is configured.", "version": settings.ai_model_version}


def _identity(source: dict) -> str:
    if source["source"] == "registry":
        checkpoint = source["checkpoint"]
        try:
            stamp = checkpoint.stat().st_mtime_ns
        except OSError:
            stamp = 0
        return f"registry:{checkpoint}:{stamp}"
    return f"{source['source']}:{source.get('version', '')}"


def build_skin_type_predictor() -> BaseSkinTypePredictor:
    source = resolve_skin_type_source()
    key = _identity(source)
    with _cache_lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached

    if source["source"] == "registry":
        predictor: BaseSkinTypePredictor = TorchSkinTypePredictor(
            source["checkpoint"], source["metadata"], CLASS_MAP_PATH, SkinTypeUncertainty()
        )
    elif source["source"] == "mock":
        predictor = MockSkinTypePredictor(source["version"], SkinTypeUncertainty())
    else:
        # A deliberately missing path, so the predictor answers
        # MODEL_UNAVAILABLE instead of inventing a result.
        missing = Path("models/missing/skin-type.pt")
        predictor = TorchSkinTypePredictor(
            missing, missing.with_name("model_metadata.json"), CLASS_MAP_PATH
        )

    with _cache_lock:
        _cache[key] = predictor
    return predictor


def clear_skin_type_cache() -> None:
    """Drop cached predictors. Used by tests and after a model activation."""
    with _cache_lock:
        _cache.clear()


def classify_skin_type(image_bytes: bytes) -> SkinTypeResult:
    return build_skin_type_predictor().predict(image_bytes)


__all__ = [
    "ANSWERABLE_CODES",
    "CLASS_MAP_PATH",
    "MODEL_NAME",
    "build_skin_type_predictor",
    "classify_skin_type",
    "clear_skin_type_cache",
    "resolve_skin_type_source",
]
