"""Optional TOTP two-factor authentication.

The guarantee under test: **an account with a confirmed second factor must never
receive tokens from a password alone.** Everything else — replay, recovery codes,
role gating, the encrypted secret — exists to keep that guarantee honest.

Two-factor is opt-in, so these tests also assert that accounts without a
credential keep signing in exactly as before. Turning the feature on must not
change anything for anybody who does not enable it.
"""

import importlib
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app.api.cookies import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, REFRESH_COOKIE
from backend.app.auth import assign_role
from backend.app.core.crypto import decrypt
from backend.app.db.models import AuditLog, TwoFactorCredential, User, UserSession

totp = importlib.import_module("backend.app.core.totp")

PASSWORD = "password123"
SELLER_EMAIL = "seller2fa@example.com"


# --- helpers --------------------------------------------------------------------


def _register(test_client, email: str) -> dict:
    response = test_client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return response.json()


def _bearer(body: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {body['access_token']}"}


def _csrf(test_client) -> dict[str, str]:
    return {CSRF_HEADER: test_client.cookies[CSRF_COOKIE]}


def _promote(session_factory, email: str, role: str) -> None:
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        assign_role(db, user, role)
        db.commit()


def _seller(client, email: str = SELLER_EMAIL) -> tuple[dict, str]:
    """A seller account signed in, plus its password.

    Registered first and promoted second: the access token already issued keeps
    working, because role checks read the database rather than the token.
    """
    test_client, session_factory = client
    headers = _bearer(_register(test_client, email))
    _promote(session_factory, email, "SELLER")
    return headers, PASSWORD


def _enable(test_client, headers: dict, password: str = PASSWORD) -> dict:
    """Run the whole setup flow and return the confirm response body."""
    setup = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    confirm = test_client.post(
        "/api/v1/two-factor/confirm", headers=headers, json={"code": totp.code_now(secret)}
    )
    assert confirm.status_code == 200, confirm.text
    return {"secret": secret, **confirm.json()}


def _login(test_client, email: str, password: str = PASSWORD):
    return test_client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _complete_login(test_client, email: str, code: str, password: str = PASSWORD):
    """Sign in through both steps, returning the second-step response."""
    first = _login(test_client, email, password)
    assert first.status_code == 200
    challenge = first.json()["challenge_token"]
    return test_client.post(
        "/api/v1/auth/login/2fa", json={"challenge_token": challenge, "code": code}
    )


# --- opt-in: nothing changes for accounts without a credential -------------------


def test_an_account_without_two_factor_signs_in_normally(client) -> None:
    test_client, _ = client
    _register(test_client, "plain@example.com")
    body = _login(test_client, "plain@example.com").json()
    assert body["two_factor_required"] is False
    assert body["access_token"]
    assert body["challenge_token"] is None


def test_status_reports_two_factor_is_off_by_default(client) -> None:
    test_client, _ = client
    headers = _bearer(_register(test_client, "status@example.com"))
    status = test_client.get("/api/v1/two-factor/status", headers=headers).json()
    assert status["enabled"] is False
    assert status["recovery_codes_remaining"] == 0


def test_a_customer_cannot_enable_two_factor(client) -> None:
    """Only the roles that hold real power may opt in."""
    test_client, _ = client
    headers = _bearer(_register(test_client, "customer@example.com"))
    response = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": PASSWORD})
    assert response.status_code == 403


def test_a_customer_cannot_confirm_a_setup_either(client) -> None:
    test_client, _ = client
    headers = _bearer(_register(test_client, "customer2@example.com"))
    response = test_client.post("/api/v1/two-factor/confirm", headers=headers, json={"code": "123456"})
    assert response.status_code == 403


def test_status_tells_a_customer_the_feature_is_unavailable(client) -> None:
    test_client, _ = client
    headers = _bearer(_register(test_client, "unavailable@example.com"))
    assert test_client.get("/api/v1/two-factor/status", headers=headers).json()["available"] is False


# --- setup ----------------------------------------------------------------------


def test_setup_returns_a_secret_and_a_provisioning_uri(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    body = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password}).json()
    assert totp.code_at(body["secret"], 1).isdigit()
    assert body["provisioning_uri"].startswith("otpauth://totp/")
    assert body["digits"] == 6
    assert body["period"] == 30


def test_setup_requires_the_current_password(client) -> None:
    """A stolen access token must not be enough to start a second factor."""
    test_client, _ = client
    headers, _ = _seller(client)
    response = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": "wrong-password"})
    assert response.status_code == 401


def test_the_secret_is_encrypted_at_rest(client) -> None:
    """A database leak must not be a complete 2FA bypass."""
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password}).json()["secret"]
    with session_factory() as db:
        stored = db.scalar(select(TwoFactorCredential))
        assert secret not in stored.secret_ciphertext
        assert decrypt(stored.secret_ciphertext) == secret


def test_setup_does_not_enable_anything(client) -> None:
    """A half-finished setup must not lock the user out of their own account."""
    test_client, session_factory = client
    headers, password = _seller(client)
    test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password})
    with session_factory() as db:
        assert db.scalar(select(TwoFactorCredential)).enabled is False
    assert test_client.get("/api/v1/two-factor/status", headers=headers).json()["enabled"] is False


def test_an_unconfirmed_setup_does_not_gate_the_login(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password})
    body = _login(test_client, SELLER_EMAIL, password).json()
    assert body["two_factor_required"] is False
    assert body["access_token"]


def test_confirming_with_a_wrong_code_is_refused(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password})
    response = test_client.post("/api/v1/two-factor/confirm", headers=headers, json={"code": "000000"})
    assert response.status_code == 401


def test_confirm_without_a_setup_is_a_404(client) -> None:
    test_client, _ = client
    headers, _ = _seller(client)
    response = test_client.post("/api/v1/two-factor/confirm", headers=headers, json={"code": "123456"})
    assert response.status_code == 404


def test_restarting_setup_replaces_the_abandoned_secret(client) -> None:
    """A code from the discarded QR must not confirm the new secret."""
    test_client, _ = client
    headers, password = _seller(client)
    first = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password}).json()["secret"]
    second = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password}).json()["secret"]
    assert first != second
    assert test_client.post(
        "/api/v1/two-factor/confirm", headers=headers, json={"code": totp.code_now(first)}
    ).status_code == 401
    assert test_client.post(
        "/api/v1/two-factor/confirm", headers=headers, json={"code": totp.code_now(second)}
    ).status_code == 200


def test_setup_is_refused_while_two_factor_is_already_enabled(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    response = test_client.post("/api/v1/two-factor/setup", headers=headers, json={"password": password})
    assert response.status_code == 409


def test_confirming_twice_is_a_conflict(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    enabled = _enable(test_client, headers, password)
    response = test_client.post(
        "/api/v1/two-factor/confirm", headers=headers, json={"code": totp.code_now(enabled["secret"])}
    )
    assert response.status_code == 409


# --- the core guarantee ---------------------------------------------------------


def test_a_password_alone_never_yields_tokens(client) -> None:
    """The whole point of the module."""
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)

    body = _login(test_client, SELLER_EMAIL, password).json()
    assert body["two_factor_required"] is True
    assert body["access_token"] is None
    assert body["refresh_token"] is None
    assert body["challenge_token"]


def test_a_challenged_login_sets_no_cookies(client) -> None:
    """No session may exist before the second factor arrives."""
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()

    _login(test_client, SELLER_EMAIL, password)
    assert ACCESS_COOKIE not in test_client.cookies
    assert REFRESH_COOKIE not in test_client.cookies
    assert CSRF_COOKIE not in test_client.cookies


def test_a_challenged_login_creates_no_session_row(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()

    # The registration in `_seller` created one session. A challenged login must
    # not add a second, because a session is what makes an access token usable.
    with session_factory() as db:
        before = db.query(UserSession).count()
    _login(test_client, SELLER_EMAIL, password)
    with session_factory() as db:
        assert db.query(UserSession).count() == before


def test_the_challenge_token_is_not_an_access_token(client) -> None:
    """A challenge must never authenticate a request."""
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()
    challenge = _login(test_client, SELLER_EMAIL, password).json()["challenge_token"]

    response = test_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {challenge}"})
    assert response.status_code == 401


def test_the_challenge_token_is_not_a_refresh_token(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()
    challenge = _login(test_client, SELLER_EMAIL, password).json()["challenge_token"]

    response = test_client.post("/api/v1/auth/refresh", json={"refresh_token": challenge})
    assert response.status_code == 401


def test_a_valid_code_completes_the_sign_in(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.cookies.clear()

    response = _complete_login(test_client, SELLER_EMAIL, totp.code_now(secret))
    assert response.status_code == 200
    body = response.json()
    assert body["two_factor_required"] is False
    assert body["access_token"]
    assert test_client.get("/api/v1/auth/me", headers=_bearer(body)).status_code == 200


def test_a_wrong_code_does_not_complete_the_sign_in(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()
    assert _complete_login(test_client, SELLER_EMAIL, "000000").status_code == 401


def test_a_forged_challenge_is_refused(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    response = test_client.post(
        "/api/v1/auth/login/2fa",
        json={"challenge_token": "not-a-jwt", "code": totp.code_now(secret)},
    )
    assert response.status_code == 401


def test_an_access_token_cannot_be_used_as_a_challenge(client) -> None:
    """The `type` claim is what separates the two; a token swap must not work."""
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    access_token = _register(test_client, "swap@example.com")["access_token"]
    response = test_client.post(
        "/api/v1/auth/login/2fa",
        json={"challenge_token": access_token, "code": totp.code_now(secret)},
    )
    assert response.status_code == 401


def test_a_challenge_for_a_disabled_account_is_refused(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.cookies.clear()
    challenge = _login(test_client, SELLER_EMAIL, password).json()["challenge_token"]

    with session_factory() as db:
        db.get(User, db.scalar(select(User.id).where(User.email == SELLER_EMAIL))).is_active = False
        db.commit()
    response = test_client.post(
        "/api/v1/auth/login/2fa", json={"challenge_token": challenge, "code": totp.code_now(secret)}
    )
    assert response.status_code == 401


def test_a_challenge_stops_working_when_the_factor_is_removed(client) -> None:
    """The factor was removed between the two steps; do not downgrade silently."""
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.cookies.clear()
    challenge = _login(test_client, SELLER_EMAIL, password).json()["challenge_token"]

    with session_factory() as db:
        db.delete(db.scalar(select(TwoFactorCredential)))
        db.commit()
    response = test_client.post(
        "/api/v1/auth/login/2fa", json={"challenge_token": challenge, "code": totp.code_now(secret)}
    )
    assert response.status_code == 401


def test_a_wrong_password_still_fails_before_the_second_factor(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    response = _login(test_client, SELLER_EMAIL, "not-the-password")
    assert response.status_code == 401
    assert "challenge_token" not in response.json().get("error", {}).get("details", {})


# --- replay ---------------------------------------------------------------------


def test_a_code_cannot_be_used_twice(client) -> None:
    """A 6-digit code stays valid for its whole step, so it must be single use."""
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.cookies.clear()

    code = totp.code_now(secret)
    assert _complete_login(test_client, SELLER_EMAIL, code).status_code == 200
    assert _complete_login(test_client, SELLER_EMAIL, code).status_code == 401


def test_the_replay_guard_does_not_block_a_later_code(client, monkeypatch) -> None:
    """The guard refuses a repeat of a spent step, not every later step.

    The clock inside `core.totp` is frozen so both logins happen inside one
    30-second step. Without that, a test that straddles a boundary would pass or
    fail depending on when it ran — a flaky test is a test nobody trusts.
    """
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.cookies.clear()

    frozen = totp.PERIOD * 100_000 + 5
    monkeypatch.setattr(totp, "time", SimpleNamespace(time=lambda: frozen))

    assert _complete_login(test_client, SELLER_EMAIL, totp.code_now(secret, at=frozen)).status_code == 200
    # One step later is still inside the ±1 verification window, and must be
    # accepted: the guard spent a step, not the account.
    assert _complete_login(test_client, SELLER_EMAIL, totp.code_now(secret, at=frozen + totp.PERIOD)).status_code == 200


# --- recovery codes -------------------------------------------------------------


def test_confirming_returns_recovery_codes(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    body = _enable(test_client, headers, password)
    assert len(body["recovery_codes"]) == 10
    assert all("-" in code for code in body["recovery_codes"])


def test_recovery_codes_are_stored_hashed_not_in_plaintext(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    codes = _enable(test_client, headers, password)["recovery_codes"]
    with session_factory() as db:
        stored = db.scalar(select(TwoFactorCredential)).recovery_code_hashes
    assert len(stored) == 10
    for code in codes:
        assert code not in stored
        assert code.replace("-", "") not in "".join(stored)


def test_a_recovery_code_completes_a_sign_in(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    codes = _enable(test_client, headers, password)["recovery_codes"]
    test_client.cookies.clear()
    assert _complete_login(test_client, SELLER_EMAIL, codes[0]).status_code == 200


def test_a_recovery_code_is_single_use(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    codes = _enable(test_client, headers, password)["recovery_codes"]
    test_client.cookies.clear()
    assert _complete_login(test_client, SELLER_EMAIL, codes[0]).status_code == 200
    assert _complete_login(test_client, SELLER_EMAIL, codes[0]).status_code == 401


def test_recovery_codes_are_case_and_separator_insensitive(client) -> None:
    """They are typed by hand from a printed page."""
    test_client, _ = client
    headers, password = _seller(client)
    codes = _enable(test_client, headers, password)["recovery_codes"]
    test_client.cookies.clear()
    typed = codes[0].lower().replace("-", " ")
    assert _complete_login(test_client, SELLER_EMAIL, typed).status_code == 200


def test_status_counts_the_remaining_recovery_codes(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    codes = _enable(test_client, headers, password)["recovery_codes"]
    test_client.cookies.clear()
    _complete_login(test_client, SELLER_EMAIL, codes[0])
    remaining = test_client.get("/api/v1/two-factor/status", headers=headers).json()
    assert remaining["recovery_codes_remaining"] == 9


def test_regenerating_recovery_codes_invalidates_the_old_ones(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    old = _enable(test_client, headers, password)["recovery_codes"]
    response = test_client.post(
        "/api/v1/two-factor/recovery-codes", headers=headers, json={"password": password}
    )
    assert response.status_code == 200
    new = response.json()["recovery_codes"]
    assert set(new).isdisjoint(set(old))

    test_client.cookies.clear()
    assert _complete_login(test_client, SELLER_EMAIL, old[0]).status_code == 401
    assert _complete_login(test_client, SELLER_EMAIL, new[0]).status_code == 200


def test_regenerating_recovery_codes_requires_the_password(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    response = test_client.post(
        "/api/v1/two-factor/recovery-codes", headers=headers, json={"password": "wrong-password"}
    )
    assert response.status_code == 401


def test_an_unknown_recovery_code_is_refused(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()
    assert _complete_login(test_client, SELLER_EMAIL, "ABCDE-FGHJK").status_code == 401


# --- disable --------------------------------------------------------------------


def test_disabling_requires_the_password_and_a_live_factor(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]

    assert test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": "wrong", "code": totp.code_now(secret)}
    ).status_code == 401
    assert test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": password, "code": "000000"}
    ).status_code == 401
    assert test_client.get("/api/v1/two-factor/status", headers=headers).json()["enabled"] is True


def test_disabling_removes_the_credential_and_restores_password_only_login(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]

    response = test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": password, "code": totp.code_now(secret)}
    )
    assert response.status_code == 200
    with session_factory() as db:
        assert db.query(TwoFactorCredential).count() == 0

    test_client.cookies.clear()
    body = _login(test_client, SELLER_EMAIL, password).json()
    assert body["two_factor_required"] is False
    assert body["access_token"]


def test_a_demoted_seller_can_still_disable_their_own_factor(client) -> None:
    """Refusing this would strand somebody whose role changed after enabling it."""
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == SELLER_EMAIL))
        user.roles.clear()
        db.commit()

    response = test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": password, "code": totp.code_now(secret)}
    )
    assert response.status_code == 200


def test_disabling_when_nothing_is_enabled_is_a_404(client) -> None:
    test_client, _ = client
    headers, _ = _seller(client)
    response = test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": PASSWORD, "code": "123456"}
    )
    assert response.status_code == 404


# --- admin reset ----------------------------------------------------------------


def test_an_admin_can_reset_a_lost_second_factor(client) -> None:
    """Otherwise an account that loses its authenticator and codes is unrecoverable."""
    test_client, session_factory = client
    seller_headers, password = _seller(client, "lost@example.com")
    _enable(test_client, seller_headers, password)

    admin_headers = _bearer(_register(test_client, "admin@example.com"))
    _promote(session_factory, "admin@example.com", "ADMIN")
    with session_factory() as db:
        seller_id = db.scalar(select(User.id).where(User.email == "lost@example.com"))

    response = test_client.post(f"/api/v1/two-factor/admin-reset/{seller_id}", headers=admin_headers)
    assert response.status_code == 200
    with session_factory() as db:
        assert db.query(TwoFactorCredential).count() == 0


def test_an_admin_reset_revokes_the_target_sessions(client) -> None:
    """The account's security posture changed, so old sessions must not survive."""
    test_client, session_factory = client
    seller_headers, password = _seller(client, "revoke-me@example.com")
    _enable(test_client, seller_headers, password)

    admin_headers = _bearer(_register(test_client, "admin2@example.com"))
    _promote(session_factory, "admin2@example.com", "ADMIN")
    with session_factory() as db:
        target_id = db.scalar(select(User.id).where(User.email == "revoke-me@example.com"))

    response = test_client.post(f"/api/v1/two-factor/admin-reset/{target_id}", headers=admin_headers)
    assert response.status_code == 200
    assert test_client.get("/api/v1/auth/me", headers=seller_headers).status_code == 401


def test_an_admin_cannot_reset_their_own_factor(client) -> None:
    """Self-reset would be a way around proving possession of a factor."""
    test_client, session_factory = client
    admin_headers = _bearer(_register(test_client, "self@example.com"))
    _promote(session_factory, "self@example.com", "ADMIN")
    with session_factory() as db:
        admin_id = db.scalar(select(User.id).where(User.email == "self@example.com"))
    response = test_client.post(f"/api/v1/two-factor/admin-reset/{admin_id}", headers=admin_headers)
    assert response.status_code == 400


def test_a_customer_cannot_reset_anybody(client) -> None:
    test_client, _ = client
    seller_headers, password = _seller(client, "victim@example.com")
    _enable(test_client, seller_headers, password)
    customer_headers = _bearer(_register(test_client, "nosy@example.com"))
    response = test_client.post("/api/v1/two-factor/admin-reset/anything", headers=customer_headers)
    assert response.status_code == 403


def test_an_admin_reset_for_a_user_without_a_credential_is_a_404(client) -> None:
    test_client, session_factory = client
    admin_headers = _bearer(_register(test_client, "admin3@example.com"))
    _promote(session_factory, "admin3@example.com", "ADMIN")
    target = _register(test_client, "no-credential@example.com")
    with session_factory() as db:
        target_id = db.scalar(select(User.id).where(User.email == "no-credential@example.com"))
    assert test_client.post(f"/api/v1/two-factor/admin-reset/{target_id}", headers=admin_headers).status_code == 404


# --- the encryption key ---------------------------------------------------------


def test_a_rotated_secret_key_refuses_the_login_instead_of_bypassing(client) -> None:
    """Fails closed: an unreadable secret must not become a password-only sign-in.

    The ciphertext is produced with a *different* Fernet key, which is what a
    `SECRET_KEY` rotation actually leaves behind. Re-encrypting with the app's
    own key would decrypt perfectly and prove nothing.
    """
    import base64
    from hashlib import sha256

    from cryptography.fernet import Fernet

    test_client, session_factory = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()

    foreign_key = base64.urlsafe_b64encode(sha256(b"a rotated secret key").digest())
    with session_factory() as db:
        credential = db.scalar(select(TwoFactorCredential))
        credential.secret_ciphertext = Fernet(foreign_key).encrypt(b"JBSWY3DPEHPK3PXP").decode("ascii")
        db.commit()

    response = _login(test_client, SELLER_EMAIL, password)
    assert response.status_code == 401
    assert "challenge_token" not in response.text


# --- audit and privacy ----------------------------------------------------------


def test_enabling_and_disabling_write_audit_rows(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    test_client.post(
        "/api/v1/two-factor/disable", headers=headers, json={"password": password, "code": totp.code_now(secret)}
    )
    with session_factory() as db:
        actions = {row.action for row in db.scalars(select(AuditLog)).all()}
    assert {"TWO_FACTOR_ENABLED", "TWO_FACTOR_DISABLED"} <= actions


def test_the_audit_log_never_contains_the_secret(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]
    with session_factory() as db:
        blob = " ".join(str(row.details) for row in db.scalars(select(AuditLog)).all())
    assert secret not in blob


def test_the_data_export_reports_two_factor_without_the_secret(client) -> None:
    test_client, _ = client
    headers, password = _seller(client)
    secret = _enable(test_client, headers, password)["secret"]

    exported = test_client.get("/api/v1/account/export", headers=headers).json()
    assert exported["two_factor"]["enabled"] is True
    assert exported["two_factor"]["recovery_codes_remaining"] == 10
    assert secret not in str(exported)
    assert "secret_ciphertext" not in str(exported)
    assert "recovery_code_hashes" not in str(exported)


def test_deleting_an_account_removes_the_credential(client) -> None:
    test_client, session_factory = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    response = test_client.request("DELETE", "/api/v1/account", headers=headers, json={"password": password})
    assert response.status_code == 200
    with session_factory() as db:
        assert db.query(TwoFactorCredential).count() == 0


# --- CSRF and rate limits -------------------------------------------------------


def test_cookie_authenticated_setup_needs_a_csrf_token(client) -> None:
    test_client, session_factory = client
    _register(test_client, "cookie2fa@example.com")
    _promote(session_factory, "cookie2fa@example.com", "SELLER")
    without = test_client.post("/api/v1/two-factor/setup", json={"password": PASSWORD})
    assert without.status_code == 403
    with_token = test_client.post(
        "/api/v1/two-factor/setup", headers=_csrf(test_client), json={"password": PASSWORD}
    )
    assert with_token.status_code == 200


def test_the_second_factor_step_is_rate_limited(client) -> None:
    from backend.app.api import ratelimit

    test_client, _ = client
    headers, password = _seller(client)
    _enable(test_client, headers, password)
    test_client.cookies.clear()

    limit, _ = ratelimit.LIMITS["auth_2fa_login"]
    challenge = _login(test_client, SELLER_EMAIL, password).json()["challenge_token"]
    statuses = [
        test_client.post(
            "/api/v1/auth/login/2fa", json={"challenge_token": challenge, "code": "000000"}
        ).status_code
        for _ in range(limit + 1)
    ]
    assert statuses[-1] == 429
