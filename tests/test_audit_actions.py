"""Audit rows for the three actions that had none: login, consent change, scan delete.

The shared write path (`api/audit.py`) and the model registry, account deletion,
session revocation, the 2FA events, contact verification and seller approval all
used it. Login, consent change and scan delete did not, which left "who changed
this consent" and "who deleted that scan" unanswerable.

One deliberate asymmetry: a **failed** login is logged, not audited. Writing an
audit row costs a database round trip, so recording only the failures of accounts
that exist would make that path measurably slower than the unknown-email path and
reintroduce the timing difference the dummy-hash equalisation removes. The test
below pins that reasoning rather than the absence of a row.
"""

import io
import random

from PIL import Image
from sqlalchemy import select

from backend.app.db.models import AuditLog, Consent, SkinScan, User

PASSWORD = "password123"


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _rows(session_factory, action: str) -> list[AuditLog]:
    with session_factory() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action)).all())


def _png(size=(256, 256)) -> bytes:
    random.seed(1)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (
                random.randint(60, 200),
                random.randint(60, 200),
                random.randint(60, 200),
            )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _scan(test_client, headers: dict[str, str]) -> str:
    test_client.put(
        "/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True}
    )
    response = test_client.post(
        "/api/v1/skin/scan",
        headers=headers,
        files={"image": ("skin.png", _png(), "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()["scan_id"]


# --- login ----------------------------------------------------------------------


def test_a_successful_login_is_audited(client) -> None:
    test_client, session_factory = client
    _register(test_client, "logged@example.com")
    assert test_client.post(
        "/api/v1/auth/login", json={"email": "logged@example.com", "password": PASSWORD}
    ).status_code == 200

    rows = _rows(session_factory, "LOGIN_SUCCEEDED")
    assert len(rows) == 1
    assert rows[0].details["method"] == "password"


def test_the_login_audit_row_names_the_account(client) -> None:
    test_client, session_factory = client
    _register(test_client, "named@example.com")
    test_client.post(
        "/api/v1/auth/login", json={"email": "named@example.com", "password": PASSWORD}
    )
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "named@example.com"))
    assert _rows(session_factory, "LOGIN_SUCCEEDED")[0].actor_user_id == user.id


def test_the_login_audit_row_never_contains_the_password(client) -> None:
    test_client, session_factory = client
    _register(test_client, "nopass@example.com")
    test_client.post(
        "/api/v1/auth/login", json={"email": "nopass@example.com", "password": PASSWORD}
    )
    with session_factory() as db:
        blob = " ".join(str(row.details) for row in db.scalars(select(AuditLog)).all())
    assert PASSWORD not in blob


def test_a_failed_login_is_not_audited(client) -> None:
    """Deliberate. See the module docstring: a row here would be a database round
    trip on one failure path only, which is a timing signal."""
    test_client, session_factory = client
    _register(test_client, "wrong@example.com")
    assert test_client.post(
        "/api/v1/auth/login", json={"email": "wrong@example.com", "password": "not-the-password"}
    ).status_code == 401
    assert _rows(session_factory, "LOGIN_FAILED") == []
    assert _rows(session_factory, "LOGIN_SUCCEEDED") == []


def test_a_registration_is_not_audited_as_a_login(client) -> None:
    """Registration already returns tokens, so an account exists before it has
    ever signed in. Counting that as a login would make the audit trail claim a
    sign-in that never happened."""
    test_client, session_factory = client
    _register(test_client, "fresh@example.com")
    assert _rows(session_factory, "LOGIN_SUCCEEDED") == []


def test_a_challenged_login_is_not_audited_until_the_second_factor(client) -> None:
    """A password alone must leave no trace of a completed sign-in."""
    from backend.app.api import two_factor
    from backend.app.auth import assign_role

    test_client, session_factory = client
    headers = _register(test_client, "challenged@example.com")
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "challenged@example.com"))
        assign_role(db, user, "SELLER")
        db.commit()

    setup = test_client.post(
        "/api/v1/two-factor/setup", headers=headers, json={"password": PASSWORD}
    )
    secret = setup.json()["secret"]
    from backend.app.core import totp

    test_client.post(
        "/api/v1/two-factor/confirm",
        headers=headers,
        json={"code": totp.code_now(secret)},
    )

    response = test_client.post(
        "/api/v1/auth/login", json={"email": "challenged@example.com", "password": PASSWORD}
    )
    assert response.json()["two_factor_required"] is True
    assert _rows(session_factory, "LOGIN_SUCCEEDED") == []
    assert two_factor.CHALLENGE_TYPE  # the challenge is not a session


# --- consent --------------------------------------------------------------------


def test_granting_consent_is_audited(client) -> None:
    test_client, session_factory = client
    headers = _register(test_client, "consent@example.com")
    test_client.put(
        "/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True}
    )
    rows = _rows(session_factory, "CONSENT_CHANGED")
    assert len(rows) == 1
    assert rows[0].details["consent_type"] == "SCAN_PROCESSING"
    assert rows[0].details["granted"] is True


def test_the_consent_row_records_the_previous_value(client) -> None:
    """"Changed to false" and "was never granted, now false" are different facts."""
    test_client, session_factory = client
    headers = _register(test_client, "previous@example.com")
    test_client.put("/api/v1/consents/RESEARCH_TRAINING", headers=headers, json={"granted": True})
    test_client.put("/api/v1/consents/RESEARCH_TRAINING", headers=headers, json={"granted": False})

    rows = _rows(session_factory, "CONSENT_CHANGED")
    assert [row.details["previous"] for row in rows] == [False, True]
    assert [row.details["granted"] for row in rows] == [True, False]


def test_the_consent_row_names_the_account(client) -> None:
    test_client, session_factory = client
    headers = _register(test_client, "who@example.com")
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True})
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "who@example.com"))
    assert _rows(session_factory, "CONSENT_CHANGED")[0].actor_user_id == user.id


def test_an_unknown_consent_type_is_not_audited(client) -> None:
    """A refused request changed nothing, so it must leave no row."""
    test_client, session_factory = client
    headers = _register(test_client, "unknown-consent@example.com")
    assert test_client.put(
        "/api/v1/consents/TELEPATHY", headers=headers, json={"granted": True}
    ).status_code == 404
    assert _rows(session_factory, "CONSENT_CHANGED") == []


def test_one_account_cannot_audit_another_accounts_consent(client) -> None:
    """A consent change is scoped to the caller's own rows, so a row written by
    one account can only ever describe that account."""
    test_client, session_factory = client
    first = _register(test_client, "own-consent@example.com")
    second = _register(test_client, "other-consent@example.com")
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=first, json={"granted": True})

    rows = _rows(session_factory, "CONSENT_CHANGED")
    assert len(rows) == 1
    with session_factory() as db:
        actor = db.get(User, rows[0].actor_user_id)
        consent = db.get(Consent, rows[0].entity_id)
    assert actor.email == "own-consent@example.com"
    assert consent.user_id == actor.id


# --- scan delete ----------------------------------------------------------------


def test_deleting_a_scan_is_audited(client) -> None:
    test_client, session_factory = client
    headers = _register(test_client, "scan-delete@example.com")
    scan_id = _scan(test_client, headers)
    assert test_client.request(
        "DELETE", f"/api/v1/skin/scans/{scan_id}", headers=headers
    ).status_code == 200

    rows = _rows(session_factory, "SCAN_DELETED")
    assert len(rows) == 1
    assert rows[0].entity_id == scan_id


def test_the_scan_row_survives_the_scan(client) -> None:
    """The point of auditing a delete: the record outlives the thing deleted."""
    test_client, session_factory = client
    headers = _register(test_client, "survives@example.com")
    scan_id = _scan(test_client, headers)
    test_client.request("DELETE", f"/api/v1/skin/scans/{scan_id}", headers=headers)
    with session_factory() as db:
        assert db.get(SkinScan, scan_id) is None
    assert len(_rows(session_factory, "SCAN_DELETED")) == 1


def test_the_scan_row_carries_no_prediction(client) -> None:
    """The row outlives the scan, so anything copied into it would undo the
    deletion the user just asked for."""
    test_client, session_factory = client
    headers = _register(test_client, "no-prediction@example.com")
    scan_id = _scan(test_client, headers)
    test_client.request("DELETE", f"/api/v1/skin/scans/{scan_id}", headers=headers)

    details = _rows(session_factory, "SCAN_DELETED")[0].details
    assert set(details) == {"image_unlinked"}


def test_deleting_a_scan_that_is_not_yours_writes_no_row(client) -> None:
    test_client, session_factory = client
    owner = _register(test_client, "owner-scan@example.com")
    thief = _register(test_client, "thief-scan@example.com")
    scan_id = _scan(test_client, owner)
    assert test_client.request(
        "DELETE", f"/api/v1/skin/scans/{scan_id}", headers=thief
    ).status_code == 404
    assert _rows(session_factory, "SCAN_DELETED") == []
    with session_factory() as db:
        assert db.get(SkinScan, scan_id) is not None


def test_deleting_a_missing_scan_writes_no_row(client) -> None:
    test_client, session_factory = client
    headers = _register(test_client, "missing-scan@example.com")
    assert test_client.request(
        "DELETE", "/api/v1/skin/scans/no-such-scan", headers=headers
    ).status_code == 404
    assert _rows(session_factory, "SCAN_DELETED") == []
