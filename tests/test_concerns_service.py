"""Which concern-detection source may answer — and what it must not do to the others.

Three capabilities now share one registry, and that is what makes this file
different from the skin-type one it is modelled on: the isolation property has
**two** directions to hold, not one.

**1. The registry lookup is scoped to this capability's model name.** An unscoped
`status == "ACTIVE"` query ordered by `updated_at` returns whichever row was
activated most recently. With three capabilities in the registry, activating a
concern model would make the condition classifier read that row, compare eight
concern codes against the six condition codes in `config/class_map.json`, and
resolve to `unavailable` — one capability silently switching another off, and only
once a real model could be activated, which is to say never in this repository and
therefore never in a test.

`test_activating_a_concern_model_switches_neither_other_capability_off` pins it in
both directions with a real database, with the rows written in the order that
triggers the bug: the condition and skin-type models first, so the concern row is
the most recent.

**2. A configured artifact that cannot serve must not fall back to the mock.**
A refusal resolves to `unavailable`. Quietly substituting a development mock would
put a plausible answer behind a broken deployment, which is the failure the whole
governance layer exists to prevent.

**3. A SkinDisNet checkpoint registered under this name is refused, not
reinterpreted.** M3.4 asks to "reuse the existing SkinDisNet model where
suitable"; the evidence in `ai/inference/concerns.py` says no reuse is possible, so
the service is where that conclusion becomes enforceable rather than merely
written down. Both layers refuse it: the registry class map is compared against
`config/concern_map.json` here, and the loader compares the artifact's own declared
classes against the eight concern codes. A future change that dropped the check
here would still be caught by the loader, and a future change that dropped both
would be caught by `tests/test_concerns.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.inference import concerns_service
from ai.inference import service as condition_service
from ai.inference import skin_type_service
from ai.inference.concerns import ANSWERABLE_CODES
from backend.app.core.config import get_settings
from backend.app.db.models import ModelVersion

CONCERN_MAP = json.loads(Path("config/concern_map.json").read_text(encoding="utf-8"))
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
    concerns_service.clear_concern_cache()
    skin_type_service.clear_skin_type_cache()
    condition_service.clear_predictor_cache()
    yield
    concerns_service.clear_concern_cache()
    skin_type_service.clear_skin_type_cache()
    condition_service.clear_predictor_cache()


def _bound_factory(client):
    """A `SessionLocal` bound to the fixture's engine.

    The services read the registry through `SessionLocal`, which is bound to the
    configured database rather than the test fixture's. Pointing it at the
    fixture's engine is what makes the rows written here the rows they read.
    """
    from sqlalchemy.orm import sessionmaker

    from backend.app.db import session as db_session_module

    _, session_factory = client
    return sessionmaker(bind=session_factory.kw["bind"], autoflush=False, autocommit=False)


def _active(session_factory, name: str, class_map: dict, tmp_path: Path, **overrides) -> str:
    """One ACTIVE registry row, with a checkpoint and the metadata beside it.

    One directory per capability, because the metadata is resolved as the
    checkpoint's sibling named `model_metadata.json`. Two checkpoints sharing a
    directory would share one metadata file, and the second `_active` call would
    overwrite the first's — leaving the condition row pointing at concern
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


# --- the three capabilities must not see each other ---------------------------


def test_activating_a_concern_model_switches_neither_other_capability_off(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The bug an unscoped registry query would have introduced, with three rows.

    The registry was per-name everywhere except in the lookup that resolves a
    predictor. With all three rows ACTIVE, an unscoped query ordered by
    `updated_at` returns whichever was written last — the concern row — and the
    condition classifier would compare eight concern codes against
    `config/class_map.json` and resolve to `unavailable`.

    All three are asserted, not just the concern one: a fix that scoped the
    lookup for this capability alone but left the others unscoped would pass an
    assertion on this module and still switch a capability off.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))

    session_factory = client[1]
    _active(session_factory, condition_service.MODEL_NAME, CONDITION_MAP, tmp_path)
    _active(session_factory, skin_type_service.MODEL_NAME, SKIN_TYPE_MAP, tmp_path)
    _active(session_factory, concerns_service.MODEL_NAME, CONCERN_MAP, tmp_path)

    assert condition_service.resolve_model_source()["source"] == "registry"
    assert skin_type_service.resolve_skin_type_source()["source"] == "registry"
    assert concerns_service.resolve_concern_source()["source"] == "registry"


def test_the_three_capabilities_register_under_different_names() -> None:
    """A shared name would make activation retire the other capability's row.

    `activate_model` retires every ACTIVE row with the same name, so two
    capabilities registered under one name would take each other out of service
    on every activation. Three names, all distinct, is the invariant.
    """
    names = {
        condition_service.MODEL_NAME,
        skin_type_service.MODEL_NAME,
        concerns_service.MODEL_NAME,
    }
    assert len(names) == 3
    assert concerns_service.MODEL_NAME == "Skin concern detector"


def test_each_capability_resolves_only_its_own_active_row(
    client, tmp_path: Path, monkeypatch
) -> None:
    """Only one of the three is ACTIVE, and the other two must still resolve.

    The concern artifact has to be able to serve for the assertion below to mean
    anything: under the shipped placeholder gate it would refuse for the unrelated
    reason that every threshold is unset, and this test would pass while proving
    nothing about scoping.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    session_factory = client[1]
    _active(session_factory, concerns_service.MODEL_NAME, CONCERN_MAP, tmp_path)

    # Neither of the others has an ACTIVE row, so each falls through to the
    # development mock rather than borrowing the concern one.
    assert concerns_service.resolve_concern_source()["source"] == "registry"
    assert skin_type_service.resolve_skin_type_source()["source"] == "mock"
    assert condition_service.resolve_model_source()["source"] == "mock"


# --- a refusal must not become a mock answer ----------------------------------


def test_a_registry_model_that_fails_the_gate_does_not_fall_back_to_the_mock(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The shipped gate is all placeholders, so this is the default state.

    A configured artifact that cannot serve must resolve to `unavailable`. Falling
    through to the development mock would put a plausible-looking answer behind a
    broken deployment, and the caller would have no way to tell.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))

    _active(client[1], concerns_service.MODEL_NAME, CONCERN_MAP, tmp_path)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "release gate" in source["reason"]


def test_a_registry_class_map_that_disagrees_with_the_file_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The first of the two layers that refuse a SkinDisNet checkpoint.

    A model registered under this capability's name whose registry class map is
    the six condition codes is refused here, before the loader is ever reached.
    The second layer — the artifact's own declared `classes` — is pinned in
    `tests/test_concerns.py`, so dropping either one leaves a test failing.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    _active(client[1], concerns_service.MODEL_NAME, CONDITION_MAP, tmp_path)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "class map" in source["reason"]
    assert "config/concern_map.json" in source["reason"]


def test_a_registry_class_map_of_a_single_concern_code_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    """A partial map is a mismatch too, not a subset that happens to be valid.

    Comparing with `declared <= map_codes` would have accepted a model answering
    only `ACNE`, and the endpoint would then silently return a one-concern answer
    for a capability that promises eight. The comparison is equality, and this
    pins that it is equality rather than containment.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    _active(client[1], concerns_service.MODEL_NAME, {"ACNE": "Acne"}, tmp_path)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "class map" in source["reason"]


def test_a_registry_row_with_no_class_map_at_all_is_not_refused_for_its_absence(
    client, tmp_path: Path, monkeypatch
) -> None:
    """`declared and declared != _map_codes()` — the empty map is skipped, not refused.

    The registry's `class_map` column is nullable, and a row that leaves it empty
    is not making a claim that contradicts the file on disk; it is making no claim.
    Refusing it here would resolve to `unavailable` for a reason that is not about
    the model, and the loader's own declared-classes check is what actually decides
    whether the artifact may serve.

    This is the one place the check is deliberately asymmetric, so it is pinned:
    an empty map reaches the loader, and the loader refuses it there.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    _active(client[1], concerns_service.MODEL_NAME, {}, tmp_path)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "registry"


def test_a_registry_model_with_no_checkpoint_file_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    model_id = _active(client[1], concerns_service.MODEL_NAME, CONCERN_MAP, tmp_path)
    with client[1]() as db:
        model = db.get(ModelVersion, model_id)
        checkpoint = Path(model.checkpoint_path)
        checkpoint.unlink()
        db.commit()

    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "checkpoint or metadata" in source["reason"]


def test_a_registry_model_with_no_metadata_file_is_refused(
    client, tmp_path: Path, monkeypatch
) -> None:
    """The metadata is resolved as the checkpoint's sibling, and both must exist.

    The refusal message names both because a half-present pair is the confusing
    case: the checkpoint is there, so the deployment looks correct, and the reason
    would otherwise read as though the checkpoint were missing too.
    """
    monkeypatch.setattr("backend.app.db.session.SessionLocal", _bound_factory(client))
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)

    model_id = _active(client[1], concerns_service.MODEL_NAME, CONCERN_MAP, tmp_path)
    with client[1]() as db:
        model = db.get(ModelVersion, model_id)
        Path(model.checkpoint_path).with_name("model_metadata.json").unlink()
        db.commit()

    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "checkpoint or metadata" in source["reason"]


# --- the default development configuration ------------------------------------


def test_development_resolves_to_the_mock() -> None:
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "mock"
    assert source["name"] == concerns_service.MODEL_NAME


def test_production_resolves_to_unavailable(monkeypatch) -> None:
    """`validate_runtime()` refuses to start with `DEV_MOCK_AI=true` outside
    development, so in production there is no mock to resolve to and no artifact
    that can pass the gate. Every call answers `MODEL_UNAVAILABLE`."""
    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "No concern-detection model is configured" in source["reason"]


def test_there_is_no_environment_variable_path_for_concerns(monkeypatch) -> None:
    """`AI_MODEL_PATH` points the condition classifier at an unregistered file.

    There is deliberately no equivalent here: a third capability reached through
    an environment variable would be a third, undeclared way to put an artifact
    into service, and the registry is the only path that names a model, versions
    it and audits its activation.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_model_path", Path("some/file.pt"))
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    source = concerns_service.resolve_concern_source()
    assert source["source"] == "unavailable"
    assert "AI_MODEL_PATH" not in source["reason"]


# --- the cache ----------------------------------------------------------------


def test_the_predictor_is_cached_per_resolved_identity() -> None:
    """A checkpoint is not re-read and re-validated on every request."""
    first = concerns_service.build_concern_predictor()
    second = concerns_service.build_concern_predictor()
    assert first is second


def test_clearing_the_cache_really_empties_it() -> None:
    concerns_service._cache["registry:/tmp/model.pt:0"] = object()
    concerns_service.clear_concern_cache()
    assert concerns_service._cache == {}


def test_an_unavailable_source_builds_a_predictor_that_answers_unavailable(
    monkeypatch,
) -> None:
    """The `else` branch of `build_concern_predictor`, which the default
    development configuration never reaches.

    In development the source resolves to `mock`, so the branch that builds a
    deliberately-missing `TorchConcernPredictor` is unreachable — and an
    unreachable branch is an untested one. This drives it by forcing the source
    to `unavailable` and asserting the predictor answers `MODEL_UNAVAILABLE`
    rather than raising at construction, which is what an unhandled
    `FileNotFoundError` in `_load` would look like from the caller's side.
    """
    monkeypatch.setattr(concerns_service, "registry_active_model", lambda _name: None)
    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    concerns_service.clear_concern_cache()

    predictor = concerns_service.build_concern_predictor()
    result = predictor.predict(b"x")
    assert result.status == "MODEL_UNAVAILABLE"
    assert result.result_source == "none"
    assert result.concerns == []
    assert result.scores == {}


def test_detect_concerns_answers_through_the_resolved_predictor() -> None:
    """The development mock, end to end through the service function.

    Uniform scores below the floor, so no concern is named and the status is
    `UNCERTAIN` — never a "clear skin" claim, because there is no such status.
    """
    from ai.inference.concerns import ConcernUncertainty

    result = concerns_service.detect_concerns(b"x")
    assert result.result_source == "mock"
    assert result.status == "UNCERTAIN"
    assert result.concerns == []
    assert set(result.scores) == set(ANSWERABLE_CODES)
    assert max(result.scores.values()) < ConcernUncertainty().minimum_label_score
