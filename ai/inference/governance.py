"""The rules that decide whether a model artifact may serve results.

Three call sites used to answer "may this artifact serve?" and each had its own
copy of the answer: `TorchSkinPredictor._load`, `resolve_model_source`'s
`_artifact_gate_status` (which exists so `/health` can answer without importing
torch), and — once M3.3 added a second capability — a third would have been
needed. Three copies of a rule whose whole job is to refuse is how a rule stops
refusing: one copy accepts `evaluation_status: None`, another accepts a metadata
file that is not an object, and the difference only shows up in production.

So the rule lives here, once, and every caller reads it.

Two properties are load-bearing:

* **A refusal is a value, not an exception.** The answer to "may this model
  serve results" must be available even when the file that decides it is
  missing, unreadable or malformed. A caller that had to handle an exception
  would eventually stop handling it.
* **Nothing here imports torch.** The API image ships without it, and a refused
  artifact must say why it was refused rather than failing with
  `No module named 'torch'`.

One gap this closes rather than duplicates. `TorchSkinPredictor._load` parsed
metadata inside a `try` that caught only `json.loads` failures, and then called
`metadata.get(...)` on whatever came back — so a metadata file containing a JSON
**array** raised `AttributeError` out of `__init__`, and a caller got a 500
instead of a refusal. `_artifact_gate_status` already handled that case; now
both do, because they are the same function.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ai.evaluation.gate import evaluate as evaluate_gate

# The only value of `evaluation_status` that lets an artifact serve. `None` is
# deliberately not accepted: a metadata file that omits the key entirely is the
# one case in which the artifact has certainly not been evaluated, and an
# earlier version read that as though it had been.
EVALUATED_STATUS = "EVALUATED"


def read_metadata(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Return `(metadata, refusal)`. Exactly one of the two is not None.

    The metadata is returned as well as the refusal so a caller can make its own
    further checks — the class-map check, the architecture — on the same parsed
    object instead of reading and parsing the file twice.
    """
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"Model metadata could not be read: {exc}"
    if not isinstance(metadata, dict):
        return None, "Model metadata is not a JSON object."
    if metadata.get("evaluation_status") != EVALUATED_STATUS:
        return None, "The model artifact has not completed evaluation."
    decision = evaluate_gate(metadata.get("metrics"))
    if not decision.passed:
        return None, "The model artifact does not pass the release gate: " + "; ".join(decision.reasons)
    return metadata, None


def artifact_refusal(path: Path) -> str | None:
    """Why this artifact may not serve, or None when it may.

    The thin form, for callers that only need the answer — `/health` resolves a
    source without loading anything, and must not claim `model_loaded` for an
    artifact the loader would refuse.
    """
    return read_metadata(path)[1]


def registry_active_model(name: str) -> dict[str, Any] | None:
    """The ACTIVE registry row for one capability, as a plain dict, or None.

    **Scoped by name, and that is the point.** The registry holds more than one
    capability — the SkinDisNet condition classifier and the M3.3 skin-type
    classifier are separate models with separate label spaces — and an unscoped
    `status == "ACTIVE"` query ordered by `updated_at` returns whichever was
    activated most recently. Activating a skin-type model would then have made
    `resolve_model_source` read that row, compare its five skin-type classes
    against the six condition classes in `config/class_map.json`, and resolve the
    scan predictor to `unavailable`. One capability would have switched the other
    off. `activate_model` already retires only same-named rows, so the registry
    was per-name everywhere except here.

    Any failure — no database, no table, no active row — resolves to None, so
    inference degrades instead of raising.
    """
    try:
        from sqlalchemy import select

        from backend.app.db.models import ModelVersion
        from backend.app.db.session import SessionLocal

        with SessionLocal() as db:
            model = db.scalar(
                select(ModelVersion)
                .where(ModelVersion.status == "ACTIVE", ModelVersion.name == name)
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


__all__ = [
    "EVALUATED_STATUS",
    "artifact_refusal",
    "read_metadata",
    "registry_active_model",
]
