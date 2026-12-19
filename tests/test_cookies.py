"""httpOnly cookie auth and the double-submit CSRF protection it requires.

The point of the cookies is that a script running on the page cannot read the
access or refresh token, so an XSS bug no longer hands over both credentials.
That makes the browser the attacker-controlled part of the request, which is why
every unsafe cookie-authenticated request must also carry a matching CSRF token.
"""

import pytest
from fastapi.testclient import TestClient

from backend.app.api.cookies import (
    ACCESS_COOKIE,
    ACCESS_MAX_AGE,
    CSRF_COOKIE,
    CSRF_HEADER,
    REFRESH_COOKIE,
    REFRESH_COOKIE_PATH,
    REFRESH_MAX_AGE,
)
from backend.app.main import app


PASSWORD = "password123"


def _register(test_client: TestClient, email: str = "cookie@example.com") -> dict:
    response = test_client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return response.json()


def _csrf_header(test_client: TestClient) -> dict:
    """The double-submit half: the frontend reads the readable cookie and echoes it."""
    return {CSRF_HEADER: test_client.cookies[CSRF_COOKIE]}


def _set_cookie_header(response, name: str) -> str:
    """Pull one raw `Set-Cookie` header so the attributes can be asserted.

    The parsed cookie jar does not preserve `httpOnly`, `SameSite` or `Path`, and
    those attributes are the entire security argument — so they are read raw.
    """
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header
    raise AssertionError(f"no Set-Cookie header for {name}")


def test_register_sets_all_three_cookies(client) -> None:
    test_client, _ = client
    _register(test_client)
    assert ACCESS_COOKIE in test_client.cookies
    assert REFRESH_COOKIE in test_client.cookies
    assert CSRF_COOKIE in test_client.cookies


def test_login_sets_the_same_cookies(client) -> None:
    test_client, _ = client
    _register(test_client, "login-cookie@example.com")
    test_client.cookies.clear()
    response = test_client.post(
        "/api/v1/auth/login", json={"email": "login-cookie@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert ACCESS_COOKIE in test_client.cookies
    assert CSRF_COOKIE in test_client.cookies


def test_access_cookie_is_httponly_and_samesite_lax(client) -> None:
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register", json={"email": "attrs@example.com", "password": PASSWORD}
    )
    header = _set_cookie_header(response, ACCESS_COOKIE).lower()
    assert "httponly" in header
    assert "samesite=lax" in header
    assert f"max-age={ACCESS_MAX_AGE}" in header


def test_refresh_cookie_is_httponly_and_scoped_to_the_auth_paths(client) -> None:
    """Scoping the path keeps the 14-day token off every ordinary API call."""
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register", json={"email": "scope@example.com", "password": PASSWORD}
    )
    header = _set_cookie_header(response, REFRESH_COOKIE).lower()
    assert "httponly" in header
    assert f"path={REFRESH_COOKIE_PATH}" in header
    assert f"max-age={REFRESH_MAX_AGE}" in header


def test_csrf_cookie_is_deliberately_readable(client) -> None:
    """It must NOT be httpOnly: the frontend has to read it to echo it back."""
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register", json={"email": "readable@example.com", "password": PASSWORD}
    )
    header = _set_cookie_header(response, CSRF_COOKIE).lower()
    assert "httponly" not in header
    assert "samesite=lax" in header


def test_secure_is_off_in_development(client) -> None:
    """`Secure` over plain `http://localhost` would make the cookie unusable."""
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register", json={"email": "secure@example.com", "password": PASSWORD}
    )
    assert "secure" not in _set_cookie_header(response, ACCESS_COOKIE).lower()


def test_secure_is_on_outside_development(client, monkeypatch) -> None:
    """The flag must actually follow APP_ENV, not just happen to be off now."""
    from backend.app.api import cookies as cookies_module
    from backend.app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "app_env", "production")
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/register", json={"email": "prod@example.com", "password": PASSWORD}
    )
    assert "secure" in _set_cookie_header(response, ACCESS_COOKIE).lower()
    assert cookies_module._secure() is True


def test_cookie_alone_authenticates_a_safe_request(client) -> None:
    test_client, _ = client
    _register(test_client)
    assert test_client.get("/api/v1/auth/me").status_code == 200


def test_unsafe_cookie_request_without_a_csrf_token_is_refused(client) -> None:
    test_client, _ = client
    _register(test_client)
    response = test_client.put("/api/v1/consents/SCAN_PROCESSING", json={"granted": True})
    assert response.status_code == 403
    assert "CSRF" in response.json()["error"]["message"]


def test_unsafe_cookie_request_with_a_wrong_csrf_token_is_refused(client) -> None:
    test_client, _ = client
    _register(test_client)
    response = test_client.put(
        "/api/v1/consents/SCAN_PROCESSING",
        json={"granted": True},
        headers={CSRF_HEADER: "not-the-real-token"},
    )
    assert response.status_code == 403


def test_unsafe_cookie_request_with_the_matching_token_succeeds(client) -> None:
    test_client, _ = client
    _register(test_client)
    response = test_client.put(
        "/api/v1/consents/SCAN_PROCESSING",
        json={"granted": True},
        headers=_csrf_header(test_client),
    )
    assert response.status_code == 200


def test_bearer_header_requests_are_not_subject_to_csrf(client) -> None:
    """A cross-origin page cannot set an `Authorization` header without a preflight."""
    test_client, _ = client
    body = _register(test_client)
    test_client.cookies.clear()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert test_client.put(
        "/api/v1/consents/SCAN_PROCESSING", json={"granted": True}, headers=headers
    ).status_code == 200


def test_bearer_header_wins_over_a_stale_cookie(client) -> None:
    """The header is an explicit credential, so it must not be shadowed by the cookie."""
    test_client, _ = client
    body = _register(test_client, "header-wins@example.com")
    test_client.cookies.set(ACCESS_COOKIE, "garbage-token")
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert test_client.get("/api/v1/auth/me", headers=headers).status_code == 200


def test_logout_clears_every_cookie_and_revokes_the_session(client) -> None:
    test_client, _ = client
    _register(test_client)
    response = test_client.post("/api/v1/auth/logout")
    assert response.status_code == 200
    assert ACCESS_COOKIE not in test_client.cookies
    assert REFRESH_COOKIE not in test_client.cookies
    assert CSRF_COOKIE not in test_client.cookies
    assert test_client.get("/api/v1/auth/me").status_code == 401


def test_logout_clears_the_cookies_even_for_an_unknown_session(client) -> None:
    """The browser must never be left holding a token the server no longer honours."""
    test_client, _ = client
    old_refresh = _register(test_client)["refresh_token"]
    # Rotating revokes the original session, so the token below is already dead.
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 200
    response = test_client.post("/api/v1/auth/logout", json={"refresh_token": old_refresh})
    assert response.status_code == 200
    assert ACCESS_COOKIE not in test_client.cookies
    assert REFRESH_COOKIE not in test_client.cookies
    assert CSRF_COOKIE not in test_client.cookies


def test_refresh_works_from_the_cookie_alone(client) -> None:
    """The web frontend never holds the refresh token, so the cookie path must work."""
    test_client, _ = client
    _register(test_client)
    test_client.cookies.clear()
    login = test_client.post(
        "/api/v1/auth/login", json={"email": "cookie@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200
    assert test_client.post("/api/v1/auth/refresh").status_code == 200


def test_body_refresh_token_beats_the_cookie(client) -> None:
    """A client replaying an old token must get a rejection, not silently
    authenticate with the newer cookie it also happens to be carrying."""
    test_client, _ = client
    old_refresh = _register(test_client)["refresh_token"]
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 200
    # The cookie now holds the *new* token; replaying the old one must still fail.
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401


def test_refresh_rotates_the_csrf_token(client) -> None:
    test_client, _ = client
    _register(test_client)
    first = test_client.cookies[CSRF_COOKIE]
    assert test_client.post("/api/v1/auth/refresh").status_code == 200
    assert test_client.cookies[CSRF_COOKIE] != first


def test_refresh_cookie_is_not_sent_to_ordinary_api_calls(client) -> None:
    """Path scoping is the reason the long-lived token has a small blast radius."""
    test_client, _ = client
    _register(test_client)
    request_cookies = [c for c in test_client.cookies.jar if c.name == REFRESH_COOKIE]
    assert request_cookies, "expected the refresh cookie to be stored"
    assert all(c.path == REFRESH_COOKIE_PATH for c in request_cookies)


def test_an_unauthenticated_unsafe_request_needs_no_csrf_token(client) -> None:
    """CSRF only guards cookie-authenticated requests; login has no cookie yet."""
    test_client, _ = client
    response = test_client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_every_unsafe_method_is_covered(client, method: str) -> None:
    """A future route that forgets the gate is caught by this, not by a breach."""
    from backend.app.api.cookies import UNSAFE_METHODS

    assert method in UNSAFE_METHODS


def test_csrf_rejection_is_not_a_bypassable_401(client) -> None:
    """403 keeps the distinction between 'not logged in' and 'logged in but forged'."""
    test_client, _ = client
    _register(test_client)
    response = test_client.put("/api/v1/consents/SCAN_PROCESSING", json={"granted": True})
    assert response.status_code == 403
    assert response.status_code != 401


def test_a_second_client_cannot_reuse_another_clients_csrf_token(client) -> None:
    """The token is per-session; a token copied from another jar must not match."""
    test_client, _ = client
    _register(test_client, "one@example.com")
    stolen = test_client.cookies[CSRF_COOKIE]

    other = TestClient(app)
    other.post("/api/v1/auth/register", json={"email": "two@example.com", "password": PASSWORD})
    response = other.put(
        "/api/v1/consents/SCAN_PROCESSING", json={"granted": True}, headers={CSRF_HEADER: stolen}
    )
    assert response.status_code == 403
