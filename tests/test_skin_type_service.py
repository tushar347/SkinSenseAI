"""Which skin-type source may answer — and what it must not do to the other one.

Two properties, and the second is the one that would have been a production
incident:

**1. The registry lookup is scoped to this capability's model name.** The registry
holds more than one model now. An unscoped `status == "ACTIVE"` query ordered by
`updated_at` returns whichever row was activated most recently, so activating a
skin-type model would have made `resolve_model_source` read that row, compare its
five skin-type classes against the six condition classes in
`config/class_map.json`, and resolve the condition predictor to `unavailable`.
One capability would have switched the other off, silently, and only once a real
model could be activated — which is to say, never in this repository, and
therefore never in a test.

`test_activating_a_skin_type_model_does_not_switch_the_condition_classifier_off`
pins it in both directions with a real database.

**2. A configured artifact that cannot serve must not fall back to the mock.**
A refusal resolves to `unavailable`. Quietly substituting a development mock
would put a plausible answer behind a broken deployment, which is the failure the
whole governance layer exists to prevent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.inference import service as condition_service
from ai.inference import skin_type_service
from ai.inference.skin_type import ANSWERABLE_CODES
from backend.app.core.config import get_settings
from backend.app.db.models import ModelVersion

SKIN_TYPE_MAP = json.loads(Path("config/skin_type_map.json").read_text(encoding="utf-8"))
CONDITION_MAP = json.loads(Path("config/class_map.json").read_text(encoding="utf-8"))

OWNED_GATE = {
    "version": 1,
    "status": "ACTIVE",
    "thresholds": {
        "macro_f1": 0.80,
        "balanced_accuracy": 0.80,
        "weighted_f1": 0.80,
        "max_expected_calibration_error": 0.10,
        "max_abstention_rate": 0.20,
        "min_per_skin_tone_macro_f1": 0.75,
        "min_per_lighting_macro_f1": 0.75,
    },
}

STRONG_METRICS = {
    "macro_f1": 0.86,
    "balanced_accuracy": 0.88,
    "weighted_f1": 0.89,
    "expected_calibration_error": 0.04,
    "abstention_rate": 0.08,
    "per_skin_tone": {"III": {"macro_f1": 0.84}},
    "per_lighting": {"daylight": {"macro_f1": 0.85}},
}


@pytest.fixture(autouse=True)
def clear_caches():
    skin_type_service.clear_skin_type_cache()
    condition_service.clear_predictor_cache()
    yield
    skin_type_service.clear_skin_type_cache()
    condition_service.clear_predictor_cache()


def _active(session_factory, name: str, class_map: dict, tmp_path: Path, **overrides) -> str:
    """One ACTIVE registry row, with a checkpoint and the metadata beside it.

    One directory per capability, because the metadata is resolved as the
    checkpoint's sibling named `model_metadata.json`. Two checkpoints sharing a
    directory would share one metadata file, and the second `_active` call would
    overwrite the first's — leaving the condition row pointing at skin-type
    metadata. A shared directory would make the isolation these tests are about
    untestable for the wrong reason.
    """
    directory = tmp_path / name.replace(" ", "-")
    directory.mkdir(parents=True, exist_ok=True)
    checkpoint = directory / "model.pt"
    checkpoint.write_bytes(b"not-a-real-checkpoint")
    metadata = checkpoint.with_name("model_metadata.json")
    metadata.write_text(
        json.dumps(
            {
                "evaluation_status": "EVALUATED",
                "model_name": name,
                "version": "0.0.1",
                "architecture": "efficientnet_b0",
                "classes": sorted(class_map),
                "metrics": STRONG_METRICS,
            }
        ),
        encoding="utf-8",
    )
    values = {
        "name": name,
        "version": "0.0.1",
        "architecture": "efficientnet_b0",
        "dataset": "SAMPLE",
        "checkpoint_path": str(checkpoint),
        "class_map": class_map,
        "metrics": STRONG_METRICS,
        "status": "ACTIVE",
    }
    values.update(overrides)
    with session_factory() as db:
        model = ModelVersion(**values)
        db.add(model)
        db.commit()
        db.refresh(model)
        return model.id


# --- the two capabilities must not see each other ------------------------------


def test_activating_a_skin_type_model_does_not_switch_the_condition_classifier_off(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The bug an unscoped registry query would have introduced.

    `activate_model` already retires only same-named rows, so the registry was
    per-name everywhere except in the lookup that resolves a predictor. With both
    rows ACTIVE, an unscoped query ordered by `updated_at` returns whichever was
    written last — and the condition classifier would then compare a skin-type
    class map against `config/class_map.json` and resolve to `unavailable`.

    Both rows are written in the order that triggers the bug: the condition model
    first, so the skin-type row is the most recent.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    # The services read the registry through `SessionLocal`, which is bound to the
    # configured database rather than the test fixture's. Point both at the
    # fixture's engine so the rows written here are the rows they read.
    _, session_factory = client
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    factory = sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)
    monkeypatch.setattr(db_session_module, "SessionLocal", factory)

    _active(session_factory, condition_service.MODEL_NAME, CONDITION_MAP, tmp_path)
    _active(session_factory, skin_type_service.MODEL_NAME, SKIN_TYPE_MAP, tmp_path)

    assert condition_service.resolve_model_source()["source"] == "registry"
    assert skin_type_service.resolve_skin_type_source()["source"] == "registry"


def test_the_two_capabilities_register_under_different_names() -> None:
    """A shared name would make activation retire the other capability's row.

    `activate_model` retires every ACTIVE row with the same name, so two
    capabilities registered under one name would take each other out of service
    on every activation.
    """
    assert skin_type_service.MODEL_NAME != condition_service.MODEL_NAME
    assert skin_type_service.MODEL_NAME == "Skin type classifier"
    assert condition_service.MODEL_NAME == "SkinDisNet classifier"


def test_each_capability_resolves_only_its_own_active_row(
    client, tmp_path: Path, monkeypatch
) -> None:
    """Only one of the two is ACTIVE, and the other must still resolve."""
    _, session_factory = client
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    factory = sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)
    monkeypatch.setattr(db_session_module, "SessionLocal", factory)
    # The skin-type artifact has to be able to serve for the assertion below to
    # mean anything: under the shipped placeholder gate it would refuse for the
    # unrelated reason that every threshold is unset.
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    _active(session_factory, skin_type_service.MODEL_NAME, SKIN_TYPE_MAP, tmp_path)

    # The condition classifier has no ACTIVE row, so it falls through to the
    # development mock rather than borrowing the skin-type one.
    assert skin_type_service.resolve_skin_type_source()["source"] == "registry"
    assert condition_service.resolve_model_source()["source"] == "mock"


# --- a refusal must not become a mock answer -----------------------------------


def test_a_registry_model_that_fails_the_gate_does_not_fall_back_to_the_mock(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The shipped gate is all placeholders, so this is the default state.

    A configured artifact that cannot serve must resolve to `unavailable`. Falling
    through to the development mock would put a plausible-looking answer behind a
    broken deployment, and the caller would have no way to tell.
    """
    _, session_factory = client
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    factory = sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)
    monkeypatch.setattr(db_session_module, "SessionLocal", factory)

    _active(session_factory, skin_type_service.MODEL_NAME, SKIN_TYPE_MAP, tmp_path)
    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "unavailable"
    assert "release gate" in source["reason"]


def test_a_registry_class_map_that_disagrees_with_the_file_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    _, session_factory = client
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    factory = sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)
    monkeypatch.setattr(db_session_module, "SessionLocal", factory)
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    _active(session_factory, skin_type_service.MODEL_NAME, {"OILY": "Oily"}, tmp_path)
    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "unavailable"
    assert "class map" in source["reason"]


def test_a_registry_model_with_no_checkpoint_file_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    _, session_factory = client
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    factory = sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)
    monkeypatch.setattr(db_session_module, "SessionLocal", factory)
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    model_id = _active(session_factory, skin_type_service.MODEL_NAME, SKIN_TYPE_MAP, tmp_path)
    with session_factory() as db:
        model = db.get(ModelVersion, model_id)
        checkpoint = Path(model.checkpoint_path)
        checkpoint.unlink()
        db.commit()

    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "unavailable"
    assert "checkpoint or metadata" in source["reason"]


# --- the default development configuration ------------------------------------


def test_development_resolves_to_the_mock() -> None:
    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "mock"
    assert source["name"] == skin_type_service.MODEL_NAME


def test_production_resolves_to_unavailable(monkeypatch) -> None:
    """`validate_runtime()` refuses to start with `DEV_MOCK_AI=true` outside
    development, so in production there is no mock to resolve to and no artifact
    that can pass the gate. Every call answers `MODEL_UNAVAILABLE`."""
    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "unavailable"
    assert "No skin-type model is configured" in source["reason"]


def test_there_is_no_environment_variable_path_for_skin_type(monkeypatch) -> None:
    """`AI_MODEL_PATH` points the condition classifier at an unregistered file.

    There is deliberately no equivalent here: a second capability reached through
    an environment variable would be a second, undeclared way to put an artifact
    into service, and the registry is the only path that names a model, versions
    it and audits its activation.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_model_path", Path("some/file.pt"))
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    source = skin_type_service.resolve_skin_type_source()
    assert source["source"] == "unavailable"
    assert "AI_MODEL_PATH" not in source["reason"]


# --- the cache ----------------------------------------------------------------


def test_the_predictor_is_cached_per_resolved_identity() -> None:
    """A checkpoint is not re-read and re-validated on every request."""
    first = skin_type_service.build_skin_type_predictor()
    second = skin_type_service.build_skin_type_predictor()
    assert first is second


def test_clearing_the_cache_really_empties_it() -> None:
    skin_type_service._cache["registry:/tmp/model.pt:0"] = object()
    skin_type_service.clear_skin_type_cache()
    assert skin_type_service._cache == {}


def test_classify_skin_type_answers_through_the_resolved_predictor() -> None:
    result = skin_type_service.classify_skin_type(b"x")
    assert result.result_source == "mock"
    assert result.status == "UNCERTAIN"
    assert set(result.scores) == set(ANSWERABLE_CODES)
