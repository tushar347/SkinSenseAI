"""Which concern-detection source may answer, and how it is cached.

The same four-step resolution the other two capabilities use, and the same two
rules that make it safe:

* **The registry lookup is scoped to this capability's model name.** The registry
  holds three capabilities now. An unscoped `status == "ACTIVE"` query ordered by
  `updated_at` returns whichever row was activated most recently, so activating a
  concern model would make the condition classifier resolve against eight concern
  codes, mismatch `config/class_map.json`, and resolve to `unavailable` — one
  capability silently switching another off. `ai/inference/governance.py` records
  the failure in full; this module is the third caller the scoping now protects.

* **A refusal resolves to `unavailable`, never to the mock.** Quietly substituting
  a development mock would put a plausible answer behind a broken deployment,
  which is the failure the governance layer exists to prevent.

There is deliberately **no `AI_MODEL_PATH` equivalent** here, for the same reason
the skin-type capability has none: an environment variable pointing a capability
at an arbitrary file is an undeclared way to put an artifact into service, and
the registry is the only path that names a model, versions it and audits it.

The class map is checked against `config/concern_map.json` as well as the
artifact's own declared classes, so a SkinDisNet checkpoint registered under this
name is refused rather than reinterpreted.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from ai.inference.concerns import (
    ANSWERABLE_CODES,
    BaseConcernPredictor,
    ConcernResult,
    ConcernUncertainty,
    MockConcernPredictor,
    TorchConcernPredictor,
)
from ai.inference.governance import artifact_refusal, registry_active_model
from backend.app.core.config import get_settings

CLASS_MAP_PATH = Path("config/concern_map.json")

# The registry name this capability registers under. `activate_model` retires
# only same-named rows, so this is also what keeps three capabilities from
# retiring each other.
MODEL_NAME = "Skin concern detector"

_cache: dict[str, BaseConcernPredictor] = {}
_cache_lock = threading.Lock()


def _map_codes() -> set[str]:
    return set(json.loads(CLASS_MAP_PATH.read_text(encoding="utf-8")))


def resolve_concern_source() -> dict:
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
                "reason": "The active concern-detection model is missing its checkpoint or metadata file.",
                "version": registry["version"],
            }
        declared = set(registry["class_map"])
        if declared and declared != _map_codes():
            return {
                "source": "unavailable",
                "reason": "The active concern-detection model's class map does not match config/concern_map.json.",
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

    return {"source": "unavailable", "reason": "No concern-detection model is configured.", "version": settings.ai_model_version}


def _identity(source: dict) -> str:
    if source["source"] == "registry":
        checkpoint = source["checkpoint"]
        try:
            stamp = checkpoint.stat().st_mtime_ns
        except OSError:
            stamp = 0
        return f"registry:{checkpoint}:{stamp}"
    return f"{source['source']}:{source.get('version', '')}"


def build_concern_predictor() -> BaseConcernPredictor:
    source = resolve_concern_source()
    key = _identity(source)
    with _cache_lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached

    if source["source"] == "registry":
        predictor: BaseConcernPredictor = TorchConcernPredictor(
            source["checkpoint"], source["metadata"], CLASS_MAP_PATH, ConcernUncertainty()
        )
    elif source["source"] == "mock":
        predictor = MockConcernPredictor(source["version"], ConcernUncertainty())
    else:
        # A deliberately missing path, so the predictor answers
        # MODEL_UNAVAILABLE instead of inventing a result.
        missing = Path("models/missing/concerns.pt")
        predictor = TorchConcernPredictor(
            missing, missing.with_name("model_metadata.json"), CLASS_MAP_PATH
        )

    with _cache_lock:
        _cache[key] = predictor
    return predictor


def clear_concern_cache() -> None:
    """Drop cached predictors. Used by tests and after a model activation."""
    with _cache_lock:
        _cache.clear()


def detect_concerns(image_bytes: bytes) -> ConcernResult:
    return build_concern_predictor().predict(image_bytes)


__all__ = [
    "ANSWERABLE_CODES",
    "CLASS_MAP_PATH",
    "MODEL_NAME",
    "build_concern_predictor",
    "clear_concern_cache",
    "detect_concerns",
    "resolve_concern_source",
]
