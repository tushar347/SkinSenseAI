"""Account deletion and personal-data export.

These back the deletion-on-request and data-export commitments in
`docs/SECURITY.md`. The deletion tests assert the *absence* of rows afterwards,
which only passes because `enable_sqlite_foreign_keys` turns the SQLite pragma
on — with it off the cascade is inert and every one of these tests fails.
"""

import io
import random

import pytest
from PIL import Image
from sqlalchemy import func, select, text

from backend.app.api import ratelimit
from backend.app.core import config
from backend.app.db.models import (
    AuditLog,
    Consent,
    Notification,
    OwnedProduct,
    SkinScan,
    User,
    UserSession,
)

PASSWORD = "password123"


def _register(test_client, email: str) -> tuple[dict[str, str], str]:
    response = test_client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    body = response.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["refresh_token"]


def _quality_png(size=(256, 256)) -> bytes:
    random.seed(1)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (random.randint(60, 200), random.randint(60, 200), random.randint(60, 200))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _make_scan(test_client, headers: dict[str, str]) -> str:
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True})
    response = test_client.post(
        "/api/v1/skin/scan", headers=headers, files={"image": ("skin.png", _quality_png(), "image/png")}
    )
    assert response.status_code == 200, response.text
    return response.json()["scan_id"]


# --- export ---------------------------------------------------------------------


def test_export_requires_authentication(client) -> None:
    test_client, _ = client
    assert test_client.get("/api/v1/account/export").status_code == 401


def test_export_returns_the_callers_own_data(client) -> None:
    test_client, _ = client
    headers, _ = _register(test_client, "export@example.com")
    scan_id = _make_scan(test_client, headers)

    body = test_client.get("/api/v1/account/export", headers=headers).json()
    assert body["account"]["email"] == "export@example.com"
    assert body["account"]["roles"] == ["USER"]
    assert body["format_version"] == 1
    assert [scan["id"] for scan in body["scans"]] == [scan_id]
    assert body["consents"], "consents must be exported"
    assert body["active_sessions"] >= 1


def test_export_never_contains_credentials(client) -> None:
    test_client, _ = client
    headers, _ = _register(test_client, "noleak@example.com")
    body = test_client.get("/api/v1/account/export", headers=headers).text
    for forbidden in ("password_hash", "refresh_token", "token_hash", PASSWORD):
        assert forbidden not in body


def test_export_is_scoped_to_the_caller(client) -> None:
    test_client, _ = client
    first, _ = _register(test_client, "mine@example.com")
    second, _ = _register(test_client, "theirs@example.com")
    _make_scan(test_client, second)

    body = test_client.get("/api/v1/account/export", headers=first).json()
    assert body["scans"] == []
    assert body["account"]["email"] == "mine@example.com"


def test_export_is_rate_limited(client) -> None:
    test_client, _ = client
    headers, _ = _register(test_client, "export-limit@example.com")
    limit, _ = ratelimit.LIMITS["account_export"]
    statuses = [test_client.get("/api/v1/account/export", headers=headers).status_code for _ in range(limit + 1)]
    assert statuses[-1] == 429


# --- deletion -------------------------------------------------------------------


def test_delete_requires_authentication(client) -> None:
    test_client, _ = client
    assert test_client.request("DELETE", "/api/v1/account", json={"password": PASSWORD}).status_code == 401


def test_delete_refuses_a_wrong_password(client) -> None:
    test_client, session_factory = client
    headers, _ = _register(test_client, "wrongpass@example.com")
    response = test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": "not-my-password"})
    assert response.status_code == 401
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_delete_removes_the_account_and_everything_attached(client) -> None:
    test_client, session_factory = client
    headers, _ = _register(test_client, "delete@example.com")
    _make_scan(test_client, headers)

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(SkinScan)) == 1
        assert db.scalar(select(func.count()).select_from(Consent)) >= 1
        assert db.scalar(select(func.count()).select_from(UserSession)) >= 1

    response = test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["success"] is True

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(SkinScan)) == 0
        assert db.scalar(select(func.count()).select_from(Consent)) == 0
        assert db.scalar(select(func.count()).select_from(UserSession)) == 0


def test_delete_invalidates_the_refresh_token(client) -> None:
    test_client, _ = client
    headers, refresh_token = _register(test_client, "revoke@example.com")
    assert test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": PASSWORD}).status_code == 200
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401


def test_delete_leaves_an_audit_row_without_the_account(client) -> None:
    test_client, session_factory = client
    headers, _ = _register(test_client, "audited@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]
    assert test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": PASSWORD}).status_code == 200

    with session_factory() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "ACCOUNT_DELETED"))
        assert entry is not None
        # actor_user_id is ON DELETE SET NULL, so the record survives the account.
        assert entry.actor_user_id is None
        assert entry.entity_id == user_id
        assert entry.details["self_service"] is True


def test_delete_does_not_touch_another_account(client) -> None:
    test_client, session_factory = client
    first, _ = _register(test_client, "keep@example.com")
    second, _ = _register(test_client, "gone@example.com")
    _make_scan(test_client, first)

    assert test_client.request("DELETE", "/api/v1/account", headers=second, json={"password": PASSWORD}).status_code == 200
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(SkinScan)) == 1
    assert test_client.get("/api/v1/skin/scans", headers=first).status_code == 200


def test_delete_unlinks_stored_images(client, monkeypatch, tmp_path) -> None:
    """Images must leave the filesystem, not just the database."""
    monkeypatch.setattr(config.get_settings(), "store_scan_images", True)
    monkeypatch.setattr(config.get_settings(), "local_storage_path", tmp_path / "private")
    test_client, _ = client
    headers, _ = _register(test_client, "images@example.com")
    _make_scan(test_client, headers)
    test_client.put("/api/v1/consents/IMAGE_HISTORY_STORAGE", headers=headers, json={"granted": True})
    _make_scan(test_client, headers)

    stored = list((tmp_path / "private").glob("*"))
    assert len(stored) == 1, "a stored image was expected before deletion"

    assert test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": PASSWORD}).status_code == 200
    assert list((tmp_path / "private").glob("*")) == []


def test_delete_is_rate_limited(client) -> None:
    test_client, _ = client
    headers, _ = _register(test_client, "delete-limit@example.com")
    limit, _ = ratelimit.LIMITS["account_delete"]
    statuses = [
        test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": "wrong-password"}).status_code
        for _ in range(limit + 1)
    ]
    assert statuses[-1] == 429


# --- foreign keys ---------------------------------------------------------------


def test_sqlite_enforces_foreign_keys(client) -> None:
    """The cascade is only real when the pragma is on. Assert it directly."""
    test_client, session_factory = client
    with session_factory() as db:
        enabled = db.connection().exec_driver_sql("PRAGMA foreign_keys").scalar()
    assert enabled == 1


def test_deleting_a_user_row_cascades_at_the_database_level(client) -> None:
    """Deleting through raw SQL, bypassing the ORM, must still cascade."""
    test_client, session_factory = client
    headers, _ = _register(test_client, "cascade@example.com")
    _make_scan(test_client, headers)
    with session_factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == "cascade@example.com"))
        db.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        db.commit()
        assert db.scalar(select(func.count()).select_from(SkinScan)) == 0
        assert db.scalar(select(func.count()).select_from(Consent)) == 0
