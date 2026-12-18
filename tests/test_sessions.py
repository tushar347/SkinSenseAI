"""Session listing and revocation must actually end a session.

The point of these tests is the failure mode they guard against: a revocation
that only marks a row, leaving the already-issued access token working until it
expires. That would make "sign out this device" a promise rather than a
mechanism, so every revocation test asserts the *next request* is refused.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.api.cookies import CSRF_COOKIE, CSRF_HEADER
from backend.app.api.sessions import MAX_ACTIVE_SESSIONS
from backend.app.db.models import AuditLog, UserSession

PASSWORD = "password123"


def _register(test_client: TestClient, email: str) -> dict:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return response.json()


def _bearer(body: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {body['access_token']}"}


def _csrf(test_client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: test_client.cookies[CSRF_COOKIE]}


def _sessions(test_client: TestClient, headers: dict) -> list[dict]:
    response = test_client.get("/api/v1/sessions", headers=headers)
    assert response.status_code == 200
    return response.json()["sessions"]


def test_a_new_account_has_exactly_one_session(client) -> None:
    test_client, _ = client
    headers = _bearer(_register(test_client, "one@example.com"))
    sessions = _sessions(test_client, headers)
    assert len(sessions) == 1
    assert sessions[0]["current"] is True


def test_listing_sessions_never_exposes_the_token_hash(client) -> None:
    """The hash is a credential; a listing that returned it would be a leak."""
    test_client, _ = client
    headers = _bearer(_register(test_client, "no-hash@example.com"))
    listed = _sessions(test_client, headers)
    assert "refresh_token_hash" not in listed[0]
    assert "refresh_token" not in listed[0]


def test_each_login_creates_a_separate_session(client) -> None:
    test_client, _ = client
    _register(test_client, "multi@example.com")
    test_client.cookies.clear()
    first = test_client.post(
        "/api/v1/auth/login", json={"email": "multi@example.com", "password": PASSWORD}
    ).json()
    test_client.cookies.clear()
    second = test_client.post(
        "/api/v1/auth/login", json={"email": "multi@example.com", "password": PASSWORD}
    ).json()

    assert first["access_token"] != second["access_token"]
    sessions = _sessions(test_client, _bearer(second))
    assert len(sessions) == 3
    assert sum(1 for item in sessions if item["current"]) == 1


def test_device_metadata_is_recorded(client) -> None:
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register",
        json={"email": "device@example.com", "password": PASSWORD},
        headers={"User-Agent": "Mozilla/5.0 (Android 14; Pixel 8)", "X-Forwarded-For": "203.0.113.7"},
    )
    listed = _sessions(test_client, _bearer(response.json()))
    assert listed[0]["user_agent"] == "Mozilla/5.0 (Android 14; Pixel 8)"
    assert listed[0]["ip_address"] == "203.0.113.7"
    assert listed[0]["last_used_at"] is not None


def test_a_very_long_user_agent_is_truncated(client) -> None:
    """The column is 300 characters; an unbounded header would break the insert."""
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register",
        json={"email": "long-agent@example.com", "password": PASSWORD},
        headers={"User-Agent": "A" * 5000},
    )
    assert response.status_code == 201
    assert len(_sessions(test_client, _bearer(response.json()))[0]["user_agent"]) == 300


def test_revoking_a_session_kills_its_access_token_immediately(client) -> None:
    """The core guarantee: the already-issued token must stop working at once."""
    test_client, _ = client
    first = _register(test_client, "revoke@example.com")
    test_client.cookies.clear()
    second = test_client.post(
        "/api/v1/auth/login", json={"email": "revoke@example.com", "password": PASSWORD}
    ).json()

    session_id = _sessions(test_client, _bearer(second))[0]["id"]
    assert test_client.get("/api/v1/auth/me", headers=_bearer(first)).status_code == 200

    assert test_client.delete(
        f"/api/v1/sessions/{session_id}", headers=_bearer(second)
    ).status_code == 200

    # The token that belonged to the revoked session is now dead.
    assert test_client.get("/api/v1/auth/me", headers=_bearer(second)).status_code == 401
    # The other device is untouched.
    assert test_client.get("/api/v1/auth/me", headers=_bearer(first)).status_code == 200


def test_a_revoked_session_cannot_refresh(client) -> None:
    test_client, _ = client
    body = _register(test_client, "no-refresh@example.com")
    session_id = _sessions(test_client, _bearer(body))[0]["id"]
    test_client.delete(f"/api/v1/sessions/{session_id}", headers=_bearer(body))
    assert test_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}
    ).status_code == 401


def test_revoking_an_already_revoked_session_is_a_404(client) -> None:
    """Revoking kills the caller's own session too, so the second attempt is
    made from a second device — otherwise it would fail with 401, not 404."""
    test_client, _ = client
    first = _register(test_client, "twice@example.com")
    test_client.cookies.clear()
    second = test_client.post(
        "/api/v1/auth/login", json={"email": "twice@example.com", "password": PASSWORD}
    ).json()

    target = [item for item in _sessions(test_client, _bearer(second)) if not item["current"]][0]
    assert test_client.delete(
        f"/api/v1/sessions/{target['id']}", headers=_bearer(second)
    ).status_code == 200
    assert test_client.delete(
        f"/api/v1/sessions/{target['id']}", headers=_bearer(second)
    ).status_code == 404


def test_a_user_cannot_revoke_somebody_elses_session(client) -> None:
    """404 rather than 403, so this cannot confirm that another session exists."""
    test_client, _ = client
    victim = _register(test_client, "victim@example.com")
    victim_session_id = _sessions(test_client, _bearer(victim))[0]["id"]

    attacker = _register(test_client, "attacker@example.com")
    response = test_client.delete(
        f"/api/v1/sessions/{victim_session_id}", headers=_bearer(attacker)
    )
    assert response.status_code == 404
    assert test_client.get("/api/v1/auth/me", headers=_bearer(victim)).status_code == 200


def test_a_user_cannot_list_somebody_elses_sessions(client) -> None:
    test_client, _ = client
    _register(test_client, "owner@example.com")
    other = _register(test_client, "other@example.com")
    assert len(_sessions(test_client, _bearer(other))) == 1


def test_revoke_all_signs_out_every_device(client) -> None:
    test_client, _ = client
    first = _register(test_client, "everywhere@example.com")
    test_client.cookies.clear()
    second = test_client.post(
        "/api/v1/auth/login", json={"email": "everywhere@example.com", "password": PASSWORD}
    ).json()

    response = test_client.delete("/api/v1/sessions", headers=_bearer(second))
    assert response.status_code == 200
    assert response.json()["revoked"] == 2
    assert test_client.get("/api/v1/auth/me", headers=_bearer(first)).status_code == 401
    assert test_client.get("/api/v1/auth/me", headers=_bearer(second)).status_code == 401


def test_revoke_all_can_keep_the_current_session(client) -> None:
    test_client, _ = client
    first = _register(test_client, "keep@example.com")
    test_client.cookies.clear()
    second = test_client.post(
        "/api/v1/auth/login", json={"email": "keep@example.com", "password": PASSWORD}
    ).json()

    response = test_client.delete(
        "/api/v1/sessions?keep_current=true", headers=_bearer(second)
    )
    assert response.status_code == 200
    assert response.json()["revoked"] == 1
    assert test_client.get("/api/v1/auth/me", headers=_bearer(first)).status_code == 401
    assert test_client.get("/api/v1/auth/me", headers=_bearer(second)).status_code == 200


def test_logout_revokes_the_session_behind_a_bearer_token(client) -> None:
    """/auth/logout matches on the refresh-token hash, which a bearer-only caller
    does not send. Signing out must still end the session."""
    test_client, _ = client
    body = _register(test_client, "bearer-logout@example.com")
    test_client.cookies.clear()
    headers = _bearer(body)
    assert test_client.get("/api/v1/auth/me", headers=headers).status_code == 200

    assert test_client.post("/api/v1/auth/logout", headers=headers).status_code == 200
    assert test_client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_revocation_needs_no_csrf_token_for_a_bearer_caller(client) -> None:
    """A cross-origin page cannot set an Authorization header without a preflight."""
    test_client, _ = client
    headers = _bearer(_register(test_client, "no-csrf@example.com"))
    session_id = _sessions(test_client, headers)[0]["id"]
    assert test_client.delete(
        f"/api/v1/sessions/{session_id}", headers=headers
    ).status_code == 200


def test_revocation_from_a_cookie_session_requires_the_csrf_token(client) -> None:
    test_client, _ = client
    _register(test_client, "cookie-revoke@example.com")
    session_id = _sessions(test_client, {})[0]["id"]
    assert test_client.delete(f"/api/v1/sessions/{session_id}").status_code == 403
    assert test_client.delete(
        f"/api/v1/sessions/{session_id}", headers=_csrf(test_client)
    ).status_code == 200


def test_sessions_are_unauthenticated_without_any_credentials(client) -> None:
    test_client, _ = client
    _register(test_client, "anon@example.com")
    test_client.cookies.clear()
    assert test_client.get("/api/v1/sessions").status_code == 401
    assert test_client.delete("/api/v1/sessions").status_code == 401
    assert test_client.delete("/api/v1/sessions/some-id").status_code == 401


def test_revocation_writes_an_audit_row(client) -> None:
    test_client, session_factory = client
    headers = _bearer(_register(test_client, "audited@example.com"))
    session_id = _sessions(test_client, headers)[0]["id"]
    test_client.delete(f"/api/v1/sessions/{session_id}", headers=headers)
    with session_factory() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "SESSION_REVOKED"))
        assert entry is not None
        assert entry.entity_id == session_id


def test_revoke_all_writes_an_audit_row_with_the_count(client) -> None:
    test_client, session_factory = client
    headers = _bearer(_register(test_client, "audited-all@example.com"))
    test_client.delete("/api/v1/sessions", headers=headers)
    with session_factory() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "SESSIONS_REVOKED"))
        assert entry is not None
        assert entry.details["revoked"] == 1


def test_the_oldest_session_is_dropped_beyond_the_cap(client) -> None:
    """The cap must evict, not refuse, so a new device never locks out the old one."""
    test_client, session_factory = client
    _register(test_client, "capped@example.com")
    for _ in range(MAX_ACTIVE_SESSIONS):
        test_client.cookies.clear()
        test_client.post(
            "/api/v1/auth/login", json={"email": "capped@example.com", "password": PASSWORD}
        )
    with session_factory() as db:
        live = db.scalars(
            select(UserSession).where(UserSession.revoked_at.is_(None))
        ).all()
        assert len(live) == MAX_ACTIVE_SESSIONS
        revoked = db.scalars(
            select(UserSession).where(UserSession.revoked_at.is_not(None))
        ).all()
        assert len(revoked) >= 1


def test_refresh_keeps_the_session_count_stable(client) -> None:
    """Rotation must not let a single device accumulate sessions forever."""
    test_client, session_factory = client
    _register(test_client, "rotating@example.com")
    for _ in range(4):
        assert test_client.post("/api/v1/auth/refresh").status_code == 200
    with session_factory() as db:
        live = db.scalars(
            select(UserSession).where(UserSession.revoked_at.is_(None))
        ).all()
        assert len(live) == 1


def test_an_expired_session_no_longer_authenticates(client, monkeypatch) -> None:
    """`expires_at` in the past must refuse, not merely stop refreshing."""
    from datetime import datetime, timedelta, timezone

    test_client, session_factory = client
    body = _register(test_client, "expired@example.com")
    with session_factory() as db:
        session = db.scalar(select(UserSession).where(UserSession.revoked_at.is_(None)))
        session.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        db.commit()

    assert test_client.get("/api/v1/auth/me", headers=_bearer(body)).status_code == 401


def test_a_token_without_a_session_id_is_refused(client) -> None:
    """A token minted before sessions carried `sid` must not be accepted."""
    from backend.app.auth import _token
    from datetime import timedelta

    test_client, session_factory = client
    body = _register(test_client, "legacy@example.com")
    from backend.app.db.models import User

    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "legacy@example.com"))
        user_id = user.id
    legacy = _token(user_id, "access", timedelta(minutes=30), session_id="")
    assert test_client.get("/api/v1/auth/me", headers=_bearer({"access_token": legacy})).status_code == 401


def test_a_token_for_a_deleted_session_is_refused(client) -> None:
    from datetime import timedelta

    from backend.app.auth import create_access_token
    from backend.app.db.models import User

    test_client, session_factory = client
    _register(test_client, "orphan@example.com")
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "orphan@example.com"))
        token = create_access_token(user.id, "session-that-was-never-created")
    assert test_client.get("/api/v1/auth/me", headers=_bearer({"access_token": token})).status_code == 401


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/sessions"),
        ("DELETE", "/api/v1/sessions"),
        ("DELETE", "/api/v1/sessions/abc"),
    ],
)
def test_session_routes_are_not_public(client, method: str, path: str) -> None:
    """Both the collection and the item route must require authentication.

    The item route only answers DELETE, so a GET would return 405 and prove
    nothing about the gate.
    """
    test_client, _ = client
    _register(test_client, "guard@example.com")
    test_client.cookies.clear()
    assert test_client.request(method, path).status_code == 401
