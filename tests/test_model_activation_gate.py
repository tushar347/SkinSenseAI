"""Activation is refused unless the model passes the release gate.

`activate_model` is the single action that lets a scan answer `is_mock: false`.
Before the gate existed it retired the previous ACTIVE row, set the status and
committed — so an admin could put an unevaluated checkpoint into service and
every scan would answer as a real result. The M3 rule is the opposite: until a
model passes `config/eval_gates.yaml`, nothing may present an AI result as real.

The shipped gate file is entirely placeholders, so **no model can be activated
in this repository at all**. That is the intended state, not a bug, and the first
test pins it.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from ai.evaluation.gate import ACTIVE_STATUS
from ai.inference import service as inference_service
from backend.app.auth import assign_role
from backend.app.db.models import AuditLog, ModelVersion, User

PASSWORD = "password123"


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _admin(client, email: str = "gate-admin@example.com") -> dict[str, str]:
    test_client, session_factory = client
    headers = _register(test_client, email)
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        assign_role(db, user, "ADMIN")
        db.commit()
    return headers


def _model(session_factory, **overrides) -> str:
    values = {
        "name": "SkinDisNet classifier",
        "version": "0.0.1-test",
        "architecture": "efficientnet_b0",
        "dataset": "SAMPLE",
        "status": "EXPERIMENTAL",
        "metrics": {},
    }
    values.update(overrides)
    with session_factory() as db:
        model = ModelVersion(**values)
        db.add(model)
        db.commit()
        db.refresh(model)
        return model.id


def _status(session_factory, model_id: str) -> str:
    with session_factory() as db:
        return db.get(ModelVersion, model_id).status


def _audit_rows(session_factory, action: str) -> list[AuditLog]:
    with session_factory() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action)).all())


# Metrics an owner-configured gate would accept, including both breakdowns.
STRONG_METRICS = {
    "macro_f1": 0.86,
    "balanced_accuracy": 0.88,
    "weighted_f1": 0.89,
    "expected_calibration_error": 0.04,
    "abstention_rate": 0.08,
    "per_skin_tone": {"III": {"macro_f1": 0.84}, "IV": {"macro_f1": 0.82}},
    "per_lighting": {"daylight": {"macro_f1": 0.85}},
}

OWNED_GATE = {
    "version": 1,
    "status": ACTIVE_STATUS,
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


# --- the shipped gate refuses everything ----------------------------------------


def test_an_unevaluated_model_cannot_be_activated(client) -> None:
    test_client, session_factory = client
    admin = _admin(client)
    model_id = _model(session_factory)

    response = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert response.status_code == 409, response.text
    assert _status(session_factory, model_id) == "EXPERIMENTAL"


def test_a_strong_model_still_cannot_be_activated_while_thresholds_are_placeholders(
    client,
) -> None:
    """The numbers are not the problem; nobody has chosen them yet.

    This is the property that makes the M3 rule true by default rather than by
    review: with the shipped file no checkpoint can be put into service, however
    good its metrics look.
    """
    test_client, session_factory = client
    admin = _admin(client, "strong-admin@example.com")
    model_id = _model(session_factory, version="0.0.2-strong", metrics=STRONG_METRICS)

    response = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert response.status_code == 409, response.text
    assert _status(session_factory, model_id) == "EXPERIMENTAL"


def test_the_refusal_names_what_blocked_it(client) -> None:
    """A 409 with no reason would leave the owner unable to act on it."""
    test_client, session_factory = client
    admin = _admin(client, "reason-admin@example.com")
    model_id = _model(session_factory, metrics=STRONG_METRICS)

    body = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin).json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_409"
    details = body["error"]["details"]
    assert details["model_id"] == model_id
    assert details["failures"]
    assert details["checks"]
    assert any("gate_status" in failure for failure in details["failures"])


def test_a_refused_activation_writes_no_audit_row(client) -> None:
    """Nothing changed, so nothing should be recorded as having changed."""
    test_client, session_factory = client
    admin = _admin(client, "quiet-admin@example.com")
    model_id = _model(session_factory)
    test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert _audit_rows(session_factory, "MODEL_ACTIVATED") == []


def test_a_refused_activation_retires_nothing(client) -> None:
    """The old ACTIVE row must survive a failed attempt to replace it.

    Retiring first and checking afterwards would leave a window with no model in
    service after a refusal.
    """
    test_client, session_factory = client
    admin = _admin(client, "no-retire-admin@example.com")
    active_id = _model(session_factory, version="0.0.1-active", status="ACTIVE")
    candidate_id = _model(session_factory, version="0.0.2-candidate", metrics=STRONG_METRICS)

    assert test_client.post(
        f"/api/v1/models/{candidate_id}/activate", headers=admin
    ).status_code == 409
    assert _status(session_factory, active_id) == "ACTIVE"


def test_an_unknown_model_is_a_404_not_a_gate_failure(client) -> None:
    """A missing row must not be answered as if it were a gate refusal."""
    test_client, _ = client
    admin = _admin(client, "unknown-admin@example.com")
    assert test_client.post(
        "/api/v1/models/no-such-model/activate", headers=admin
    ).status_code == 404


# --- a gate the owner has configured --------------------------------------------


def test_a_passing_model_is_activated_and_audited(client, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    test_client, session_factory = client
    admin = _admin(client, "ok-admin@example.com")
    model_id = _model(session_factory, metrics=STRONG_METRICS)

    response = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert response.status_code == 200, response.text
    assert _status(session_factory, model_id) == "ACTIVE"

    rows = _audit_rows(session_factory, "MODEL_ACTIVATED")
    assert len(rows) == 1
    assert rows[0].entity_id == model_id
    assert rows[0].details["version"] == "0.0.1-test"


def test_activating_retires_the_previous_active_version(client, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    test_client, session_factory = client
    admin = _admin(client, "swap-admin@example.com")
    old_id = _model(session_factory, version="0.0.1-old", status="ACTIVE")
    new_id = _model(session_factory, version="0.0.2-new", metrics=STRONG_METRICS)

    assert test_client.post(f"/api/v1/models/{new_id}/activate", headers=admin).status_code == 200
    assert _status(session_factory, old_id) == "RETIRED"
    assert _status(session_factory, new_id) == "ACTIVE"


def test_a_model_that_fails_a_configured_threshold_is_refused(client, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    test_client, session_factory = client
    admin = _admin(client, "weak-admin@example.com")
    model_id = _model(session_factory, metrics=dict(STRONG_METRICS, macro_f1=0.50))

    response = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert response.status_code == 409
    assert _status(session_factory, model_id) == "EXPERIMENTAL"


def test_a_model_without_skin_tone_data_cannot_pass_a_fairness_gate(client, monkeypatch) -> None:
    """The fairness floor is the reason the empty breakdown must not read as clean."""
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    test_client, session_factory = client
    admin = _admin(client, "fairness-admin@example.com")
    no_groups = {key: value for key, value in STRONG_METRICS.items() if key != "per_skin_tone"}
    model_id = _model(session_factory, metrics=no_groups)

    response = test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin)
    assert response.status_code == 409
    assert any(
        "min_per_skin_tone_macro_f1" in failure
        for failure in response.json()["error"]["details"]["failures"]
    )


# --- the predictor cache --------------------------------------------------------


def test_activation_drops_the_cached_predictor(client, monkeypatch) -> None:
    """A new ACTIVE row changes which source `resolve_model_source` picks.

    The predictor cache is keyed on that source, so without an explicit clear the
    process keeps serving whatever was resolved before the activation.
    """
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    test_client, session_factory = client
    admin = _admin(client, "cache-admin@example.com")
    model_id = _model(session_factory, metrics=STRONG_METRICS)

    calls: list[str] = []
    # Patched on the route module, not on `ai.inference.service`: the route
    # bound the name at import, so that module attribute is not what it calls.
    monkeypatch.setattr(
        "backend.app.api.model_registry.clear_predictor_cache",
        lambda: calls.append("cleared"),
    )
    assert test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin).status_code == 200
    assert calls == ["cleared"]


def test_a_refused_activation_does_not_touch_the_cache(client, monkeypatch) -> None:
    test_client, session_factory = client
    admin = _admin(client, "cache-quiet-admin@example.com")
    model_id = _model(session_factory)

    calls: list[str] = []
    monkeypatch.setattr(
        "backend.app.api.model_registry.clear_predictor_cache",
        lambda: calls.append("cleared"),
    )
    assert test_client.post(f"/api/v1/models/{model_id}/activate", headers=admin).status_code == 409
    assert calls == []


def test_retiring_drops_the_cached_predictor(client, monkeypatch) -> None:
    """Retiring the ACTIVE row changes the resolved source in the other direction.

    A stale cached predictor would keep serving a model the registry no longer
    considers active.
    """
    test_client, session_factory = client
    admin = _admin(client, "cache-retire-admin@example.com")
    model_id = _model(session_factory, status="ACTIVE")

    calls: list[str] = []
    monkeypatch.setattr(
        "backend.app.api.model_registry.clear_predictor_cache",
        lambda: calls.append("cleared"),
    )
    assert test_client.post(f"/api/v1/models/{model_id}/retire", headers=admin).status_code == 200
    assert calls == ["cleared"]


def test_clearing_the_predictor_cache_actually_empties_it() -> None:
    """The route's call is only worth making if the function does what it says."""
    inference_service._cache["registry:/tmp/model.pt:0"] = object()
    inference_service.clear_predictor_cache()
    assert inference_service._cache == {}


# --- what `/health` is allowed to claim -----------------------------------------
#
# `/health` reports `model_loaded` for a `registry` or `env` source. An artifact
# the loader will refuse must therefore not resolve to one of those, or the
# health endpoint claims a real model is serving while every scan answers
# `MODEL_UNAVAILABLE`.


def _artifact(tmp_path, **metadata_overrides):
    """A checkpoint and metadata pair the gate check will read."""
    checkpoint = tmp_path / "model.pt"
    checkpoint.write_bytes(b"not-a-real-checkpoint")
    metadata = {
        "evaluation_status": "EVALUATED",
        "architecture": "efficientnet_b0",
        "classes": ["AD", "CD", "EC", "SC", "SD", "TC"],
        "metrics": STRONG_METRICS,
    }
    metadata.update(metadata_overrides)
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return checkpoint, metadata_path


def test_the_artifact_gate_status_refuses_an_unevaluated_artifact(tmp_path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path, evaluation_status=None)
    reason = inference_service._artifact_gate_status(metadata_path)
    assert reason is not None
    assert "not completed evaluation" in reason


def test_the_artifact_gate_status_refuses_an_artifact_that_fails_the_gate(tmp_path) -> None:
    checkpoint, metadata_path = _artifact(tmp_path)
    reason = inference_service._artifact_gate_status(metadata_path)
    assert reason is not None
    assert "release gate" in reason


def test_the_artifact_gate_status_refuses_unreadable_metadata(tmp_path) -> None:
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("{ not json", encoding="utf-8")
    assert inference_service._artifact_gate_status(metadata_path) is not None


def test_the_artifact_gate_status_refuses_metadata_that_is_not_an_object(tmp_path) -> None:
    metadata_path = tmp_path / "model_metadata.json"
    metadata_path.write_text("[1, 2, 3]", encoding="utf-8")
    assert inference_service._artifact_gate_status(metadata_path) is not None


def test_the_artifact_gate_status_allows_an_artifact_that_passes(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    checkpoint, metadata_path = _artifact(tmp_path)
    assert inference_service._artifact_gate_status(metadata_path) is None


def test_an_env_model_that_fails_the_gate_does_not_resolve_to_env(tmp_path, monkeypatch) -> None:
    """The point of the check: `/health` must not report `model_loaded`.

    Without it the source resolves to `env`, the health endpoint says a model is
    loaded, and every scan still answers `MODEL_UNAVAILABLE`.
    """
    checkpoint, metadata_path = _artifact(tmp_path)
    monkeypatch.setattr(
        inference_service, "_registry_active_model", lambda: None
    )
    monkeypatch.setattr(
        inference_service.get_settings(), "ai_model_path", checkpoint
    )
    source = inference_service.resolve_model_source()
    assert source["source"] == "unavailable"
    assert "release gate" in source["reason"]


def test_an_env_model_that_passes_the_gate_resolves_to_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("ai.evaluation.gate.load_gate_config", lambda: OWNED_GATE)
    checkpoint, metadata_path = _artifact(tmp_path)
    monkeypatch.setattr(
        inference_service, "_registry_active_model", lambda: None
    )
    monkeypatch.setattr(
        inference_service.get_settings(), "ai_model_path", checkpoint
    )
    source = inference_service.resolve_model_source()
    assert source["source"] == "env"


def test_a_registry_model_that_fails_the_gate_does_not_resolve_to_registry(
    tmp_path, monkeypatch
) -> None:
    checkpoint, metadata_path = _artifact(tmp_path)
    monkeypatch.setattr(
        inference_service,
        "_registry_active_model",
        lambda: {
            "id": "m1",
            "name": "SkinDisNet classifier",
            "version": "0.0.1",
            "checkpoint_path": str(checkpoint),
            "class_map": json.loads(Path("config/class_map.json").read_text(encoding="utf-8")),
        },
    )
    source = inference_service.resolve_model_source()
    assert source["source"] == "unavailable"
    assert "release gate" in source["reason"]


def test_health_does_not_claim_a_model_is_loaded_for_a_refused_artifact(
    client, tmp_path, monkeypatch
) -> None:
    """The end of the chain: an ACTIVE registry row whose artifact fails the gate."""
    test_client, _ = client
    checkpoint, _ = _artifact(tmp_path)
    monkeypatch.setattr(
        inference_service,
        "_registry_active_model",
        lambda: {
            "id": "m1",
            "name": "SkinDisNet classifier",
            "version": "0.0.1",
            "checkpoint_path": str(checkpoint),
            "class_map": json.loads(Path("config/class_map.json").read_text(encoding="utf-8")),
        },
    )
    assert test_client.get("/api/v1/health").json()["ai"] == "unavailable"


# --- who may activate -----------------------------------------------------------


def test_a_customer_cannot_activate_a_model(client) -> None:
    test_client, session_factory = client
    model_id = _model(session_factory)
    customer = _register(test_client, "customer@example.com")
    assert test_client.post(
        f"/api/v1/models/{model_id}/activate", headers=customer
    ).status_code == 403
    assert _status(session_factory, model_id) == "EXPERIMENTAL"


def test_an_unauthenticated_caller_cannot_activate_a_model(client) -> None:
    test_client, session_factory = client
    model_id = _model(session_factory)
    test_client.cookies.clear()
    assert test_client.post(f"/api/v1/models/{model_id}/activate").status_code == 401


@pytest.mark.parametrize("action", ["activate", "retire", "candidate"])
def test_every_registry_mutation_is_admin_only(client, action: str) -> None:
    test_client, session_factory = client
    model_id = _model(session_factory)
    customer = _register(test_client, f"cust-{action}@example.com")
    assert test_client.post(
        f"/api/v1/models/{model_id}/{action}", headers=customer
    ).status_code == 403


def test_a_customer_cannot_list_models(client) -> None:
    test_client, _ = client
    customer = _register(test_client, "lister@example.com")
    assert test_client.get("/api/v1/models", headers=customer).status_code == 403


def test_retiring_is_ungated_and_still_audited(client) -> None:
    """Retiring can only ever remove a model from service, so it needs no gate."""
    test_client, session_factory = client
    admin = _admin(client, "retire-admin@example.com")
    model_id = _model(session_factory, status="ACTIVE")

    assert test_client.post(f"/api/v1/models/{model_id}/retire", headers=admin).status_code == 200
    assert _status(session_factory, model_id) == "RETIRED"
    assert len(_audit_rows(session_factory, "MODEL_RETIRED")) == 1


def test_promotion_to_candidate_is_not_activation(client) -> None:
    """CANDIDATE must stay reachable without the gate, or the registry has no
    pre-activation state at all."""
    test_client, session_factory = client
    admin = _admin(client, "candidate-admin@example.com")
    model_id = _model(session_factory)

    assert test_client.post(f"/api/v1/models/{model_id}/candidate", headers=admin).status_code == 200
    assert _status(session_factory, model_id) == "CANDIDATE"


def test_only_an_experimental_model_can_be_promoted(client) -> None:
    test_client, session_factory = client
    admin = _admin(client, "promote-admin@example.com")
    model_id = _model(session_factory, status="ACTIVE")
    assert test_client.post(
        f"/api/v1/models/{model_id}/candidate", headers=admin
    ).status_code == 409
