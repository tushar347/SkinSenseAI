"""Predictor selection.

Resolution order, most governed first:

1. The ``ACTIVE`` row in the ``model_versions`` registry. Activating a model in
   the admin API is what puts it into service, so this is the authoritative path.
2. ``AI_MODEL_PATH`` from the environment, for local experiments that have not
   been registered.
3. A development mock, only when ``APP_ENV=development`` and ``DEV_MOCK_AI=true``.
   Mock results are always flagged ``is_mock=True`` so the UI can never present
   them as real.
4. Otherwise a deliberately missing path, which makes the predictor return
   ``MODEL_UNAVAILABLE`` instead of inventing a result.

Both real sources are additionally required to clear ``config/eval_gates.yaml``,
which is checked here as well as at activation time: an artifact that cannot pass
resolves to ``unavailable``, so ``/health`` cannot report ``model_loaded`` for a
model whose every scan would answer ``MODEL_UNAVAILABLE``.

The built predictor is cached per resolved model identity so a checkpoint is not
re-read and re-validated on every request. A new activation produces a new
identity and therefore a new predictor.
"""

import json
import threading
from pathlib import Path

from ai.inference.predictor import BaseSkinPredictor, MockSkinPredictor, TorchSkinPredictor
from ai.inference.schemas import PredictionResult, UncertaintyConfig
from backend.app.core.config import get_settings

CLASS_MAP_PATH = Path("config/class_map.json")

_cache: dict[str, BaseSkinPredictor] = {}
_cache_lock = threading.Lock()


def _registry_active_model() -> dict | None:
    """Return the ACTIVE registry model as a plain dict, or None.

    Any failure (no database, no table, no active row) resolves to None so that
    inference degrades instead of raising.
    """
    try:
        from sqlalchemy import select

        from backend.app.db.models import ModelVersion
        from backend.app.db.session import SessionLocal

        with SessionLocal() as db:
            model = db.scalar(
                select(ModelVersion)
                .where(ModelVersion.status == "ACTIVE")
                .order_by(ModelVersion.updated_at.desc())
            )
            if model is None or not model.checkpoint_path:
                return None
            return {
                "id": model.id,
                "name": model.name,
                "version": model.version,
                "checkpoint_path": model.checkpoint_path,
                "class_map": model.class_map or {},
            }
    except Exception:
        return None


def _class_map_keys() -> set[str]:
    return set(json.loads(CLASS_MAP_PATH.read_text(encoding="utf-8")))


def _artifact_gate_status(metadata_path: Path) -> str | None:
    """Return why this artifact may not serve, or None when it may.

    The same two checks `TorchSkinPredictor._load` makes, read without loading
    torch. `resolve_model_source` feeds `/health`, which reports `model_loaded`
    for a `registry` or `env` source — so a source the loader will refuse must
    not resolve to one of those, or the health endpoint claims a real model is
    serving while every scan answers `MODEL_UNAVAILABLE`.
    """
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return f"Model metadata could not be read: {exc}"
    if not isinstance(metadata, dict):
        return "Model metadata is not a JSON object."
    if metadata.get("evaluation_status") != "EVALUATED":
        return "The model artifact has not completed evaluation."
    from ai.evaluation.gate import evaluate as evaluate_gate

    decision = evaluate_gate(metadata.get("metrics"))
    if not decision.passed:
        return "The model artifact does not pass the release gate: " + "; ".join(decision.reasons)
    return None


def resolve_model_source() -> dict:
    """Describe which model source will be used, without loading anything.

    ``source`` is one of ``registry``, ``env``, ``mock``, ``unavailable``.
    """
    settings = get_settings()

    registry = _registry_active_model()
    if registry is not None:
        checkpoint = Path(registry["checkpoint_path"])
        metadata = checkpoint.with_name("model_metadata.json")
        if not checkpoint.is_file() or not metadata.is_file():
            return {
                "source": "unavailable",
                "reason": "The active registry model is missing its checkpoint or metadata file.",
                "version": registry["version"],
            }
        declared = set(registry["class_map"])
        if declared and declared != _class_map_keys():
            return {
                "source": "unavailable",
                "reason": "The active registry model class map does not match config/class_map.json.",
                "version": registry["version"],
            }
        refusal = _artifact_gate_status(metadata)
        if refusal is not None:
            return {"source": "unavailable", "reason": refusal, "version": registry["version"]}
        return {
            "source": "registry",
            "checkpoint": checkpoint,
            "metadata": metadata,
            "version": registry["version"],
            "name": registry["name"],
        }

    if settings.ai_model_path:
        checkpoint = Path(settings.ai_model_path)
        metadata = checkpoint.with_name("model_metadata.json")
        if not checkpoint.is_file() or not metadata.is_file():
            return {
                "source": "unavailable",
                "reason": "AI_MODEL_PATH is set but the checkpoint or metadata file is missing.",
                "version": settings.ai_model_version,
            }
        refusal = _artifact_gate_status(metadata)
        if refusal is not None:
            return {"source": "unavailable", "reason": refusal, "version": settings.ai_model_version}
        return {
            "source": "env",
            "checkpoint": checkpoint,
            "metadata": metadata,
            "version": settings.ai_model_version,
            "name": "SkinDisNet classifier",
        }

    if settings.app_env == "development" and settings.dev_mock_ai:
        return {"source": "mock", "version": settings.ai_model_version, "name": "SkinDisNet classifier"}

    return {"source": "unavailable", "reason": "No model is configured.", "version": settings.ai_model_version}


def _identity(source: dict) -> str:
    if source["source"] in ("registry", "env"):
        checkpoint = source["checkpoint"]
        try:
            stamp = checkpoint.stat().st_mtime_ns
        except OSError:
            stamp = 0
        return f"{source['source']}:{checkpoint}:{stamp}"
    return f"{source['source']}:{source.get('version', '')}"


def build_predictor() -> BaseSkinPredictor:
    source = resolve_model_source()
    key = _identity(source)
    with _cache_lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached

    if source["source"] in ("registry", "env"):
        predictor: BaseSkinPredictor = TorchSkinPredictor(
            source["checkpoint"], source["metadata"], CLASS_MAP_PATH
        )
    elif source["source"] == "mock":
        predictor = MockSkinPredictor(CLASS_MAP_PATH, source["version"], UncertaintyConfig())
    else:
        missing = Path("models/missing/model.pt")
        predictor = TorchSkinPredictor(missing, missing.with_name("model_metadata.json"), CLASS_MAP_PATH)

    with _cache_lock:
        _cache[key] = predictor
    return predictor


def clear_predictor_cache() -> None:
    """Drop cached predictors. Used by tests and after a model activation."""
    with _cache_lock:
        _cache.clear()


def predict(image_bytes: bytes) -> PredictionResult:
    return build_predictor().predict(image_bytes)
