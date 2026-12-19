"""Audit logging: the single write path must not leak credentials or break requests."""

import pytest
from sqlalchemy import select

from backend.app.api.audit import REDACTED, _scrub, record
from backend.app.db.models import AuditLog, User


def _make_user(db_session, email: str = "actor@example.com") -> str:
    """A real user row: `audit_logs.actor_user_id` is a foreign key and the
    pragma is on, so a made-up actor id is rejected by the database."""
    user = User(email=email, password_hash="not-a-real-hash")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user.id


def test_record_writes_a_row(db_session) -> None:
    actor_id = _make_user(db_session)
    entry = record(
        db_session,
        action="SELLER_APPROVED",
        actor_user_id=actor_id,
        entity_type="seller",
        entity_id="seller-1",
        details={"business_name": "Sample Shop"},
    )
    db_session.commit()
    assert entry is not None
    stored = db_session.scalar(select(AuditLog).where(AuditLog.action == "SELLER_APPROVED"))
    assert stored.actor_user_id == actor_id
    assert stored.details == {"business_name": "Sample Shop"}


def test_record_rejects_an_actor_that_does_not_exist(db_session) -> None:
    """With foreign keys enforced, a dangling actor id must not be persistable."""
    from sqlalchemy.exc import IntegrityError

    record(db_session, action="DANGLING_ACTOR", actor_user_id="no-such-user")
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_record_defaults_details_to_an_empty_dict(db_session) -> None:
    record(db_session, action="NO_DETAILS")
    db_session.commit()
    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "NO_DETAILS")).details == {}


@pytest.mark.parametrize(
    "key",
    ["password", "new_password", "token", "refresh_token", "secret", "SECRET_KEY", "authorization", "api_key", "credential"],
)
def test_scrub_redacts_credential_shaped_keys(key: str) -> None:
    assert _scrub({"value": "hunter2"}, key) == REDACTED
    assert _scrub({"value": "hunter2"}, key.upper()) == REDACTED


def test_scrub_redacts_nested_credentials() -> None:
    scrubbed = _scrub({"outer": {"password": "hunter2", "name": "kept"}, "list": [{"token": "t"}]})
    assert scrubbed["outer"]["password"] == REDACTED
    assert scrubbed["outer"]["name"] == "kept"
    assert scrubbed["list"][0]["token"] == REDACTED


def test_scrub_leaves_ordinary_values_alone() -> None:
    payload = {"count": 3, "names": ["a", "b"], "flag": True, "none": None}
    assert _scrub(payload) == payload


def test_record_redacts_before_persisting(db_session) -> None:
    record(db_session, action="LOGIN_FAILED", details={"email": "a@b.c", "password": "hunter2"})
    db_session.commit()
    stored = db_session.scalar(select(AuditLog).where(AuditLog.action == "LOGIN_FAILED"))
    assert stored.details == {"email": "a@b.c", "password": REDACTED}
    assert "hunter2" not in str(stored.details)


def test_record_never_raises_into_the_request(db_session, monkeypatch) -> None:
    """An audit failure must not turn a completed action into a 500."""

    def explode(*_args, **_kwargs):
        raise RuntimeError("database is unhappy")

    monkeypatch.setattr("backend.app.api.audit.AuditLog", explode)
    assert record(db_session, action="WILL_FAIL") is None


def test_model_registry_writes_through_the_shared_path(client) -> None:
    """The registry used to build AuditLog rows itself; it must use record() now."""
    from backend.app.auth import assign_role
    from backend.app.db.models import ModelVersion, User

    test_client, session_factory = client
    registered = test_client.post(
        "/api/v1/auth/register", json={"email": "registry@example.com", "password": "password123"}
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "registry@example.com"))
        assign_role(db, user, "ADMIN")
        model = ModelVersion(
            name="SkinDisNet classifier",
            version="0.0.1-test",
            architecture="efficientnet_b0",
            dataset="SAMPLE",
            status="EXPERIMENTAL",
            metrics={},
        )
        db.add(model)
        db.commit()
        db.refresh(model)
        model_id = model.id

    assert test_client.post(f"/api/v1/models/{model_id}/candidate", headers=headers).status_code == 200
    with session_factory() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "MODEL_REGISTERED"))
        assert entry is not None
        assert entry.entity_id == model_id
