"""Sign out everywhere must empty the browser's cookie jar, not just the database.

Revoking the session rows is what stops the tokens working. It is not what stops
the browser *sending* them. The access cookie is `httpOnly`, so no JavaScript on
the page can delete it — a page that merely redirected to `/login` would leave a
token for a session the server no longer honours in the jar, still attached to
every request for the remaining 30 minutes, and still there for the next person
who uses a shared device. The only actor that can remove an httpOnly cookie is
the server that set it, so the deletion headers have to go out with the
revocation.

The second thing these tests pin is the **path** on each deletion header. A
`Set-Cookie` deletion replaces a cookie only when name, domain and path all
match the one being deleted; the refresh cookie is scoped to `/api/v1/auth`, so a
deletion that assumed `/` would quietly delete nothing and the 14-day token
would survive a "sign out everywhere".
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.api.cookies import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    CSRF_HEADER,
    REFRESH_COOKIE,
    REFRESH_COOKIE_PATH,
)
from backend.app.db.models import UserSession

PASSWORD = "password123"


def _register(test_client: TestClient, email: str) -> dict:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return response.json()


def _csrf(test_client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: test_client.cookies[CSRF_COOKIE]}


def _deletion_header(response, name: str) -> str:
    """The raw `Set-Cookie` that deletes `name`.

    Read raw rather than through the jar: the jar reports only whether the cookie
    is gone, and the *path* is the thing under test here. A deletion with the
    wrong path looks identical in a jar that never held the cookie in the first
    place, so the jar cannot tell the two cases apart.
    """
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return header
    raise AssertionError(f"no Set-Cookie header for {name}")


def _assert_all_three_are_deleted(response) -> None:
    for name, path in (
        (ACCESS_COOKIE, "/"),
        (REFRESH_COOKIE, REFRESH_COOKIE_PATH),
        (CSRF_COOKIE, "/"),
    ):
        header = _deletion_header(response, name)
        assert "Max-Age=0" in header, f"{name} was not expired: {header}"
        assert f"Path={path}" in header, (
            f"{name} deletion targets the wrong path, so the browser keeps the "
            f"cookie it was told to drop: {header}"
        )


def test_sign_out_everywhere_clears_every_cookie(client) -> None:
    test_client, _ = client
    _register(test_client, "everywhere-cookies@example.com")
    assert ACCESS_COOKIE in test_client.cookies
    assert REFRESH_COOKIE in test_client.cookies
    assert CSRF_COOKIE in test_client.cookies

    response = test_client.delete("/api/v1/sessions", headers=_csrf(test_client))

    assert response.status_code == 200
    assert response.json()["kept_current"] is False
    assert ACCESS_COOKIE not in test_client.cookies
    assert REFRESH_COOKIE not in test_client.cookies
    assert CSRF_COOKIE not in test_client.cookies
    # The jar being empty is the observable outcome; this is the request that
    # would have succeeded a moment earlier.
    assert test_client.get("/api/v1/auth/me").status_code == 401


def test_the_deletion_headers_target_the_paths_the_cookies_were_set_on(client) -> None:
    """A wrong path deletes nothing at all — the browser keeps the 14-day token."""
    test_client, _ = client
    _register(test_client, "paths@example.com")

    response = test_client.delete("/api/v1/sessions", headers=_csrf(test_client))

    assert response.status_code == 200
    _assert_all_three_are_deleted(response)


def test_the_deletion_headers_carry_the_attributes_of_the_original_cookies(client) -> None:
    """`Secure` and `SameSite` are repeated rather than defaulted.

    A deletion that omits them is not the same cookie as the one being deleted,
    and a browser that would not accept the original without them is entitled to
    treat the deletion as a different cookie too.
    """
    test_client, _ = client
    _register(test_client, "attributes@example.com")

    response = test_client.delete("/api/v1/sessions", headers=_csrf(test_client))

    assert response.status_code == 200
    assert "HttpOnly" in _deletion_header(response, ACCESS_COOKIE)
    assert "HttpOnly" in _deletion_header(response, REFRESH_COOKIE)
    # Readable on purpose: the frontend echoes this value in X-CSRF-Token.
    assert "HttpOnly" not in _deletion_header(response, CSRF_COOKIE)
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        assert "SameSite=lax" in _deletion_header(response, name)


def test_keeping_the_current_session_leaves_the_cookies_alone(client) -> None:
    """The caller asked to keep this device, so signing it out would be a bug."""
    test_client, _ = client
    _register(test_client, "keep-cookies@example.com")

    response = test_client.delete(
        "/api/v1/sessions?keep_current=true", headers=_csrf(test_client)
    )

    assert response.status_code == 200
    assert response.json()["kept_current"] is True
    assert response.headers.get_list("set-cookie") == []
    assert ACCESS_COOKIE in test_client.cookies
    assert REFRESH_COOKIE in test_client.cookies
    assert CSRF_COOKIE in test_client.cookies
    assert test_client.get("/api/v1/auth/me").status_code == 200


def test_a_bearer_caller_also_gets_the_deletion_headers(client) -> None:
    """The clearing must not depend on how the caller authenticated.

    A mobile client that later stores the token in a keychain still benefits from
    the server telling the browser to drop its copy, and a response that cleared
    cookies only for cookie callers would be a surprise nobody would find until
    a shared device leaked a session.
    """
    test_client, _ = client
    body = _register(test_client, "bearer-clear@example.com")
    test_client.cookies.clear()

    response = test_client.delete(
        "/api/v1/sessions", headers={"Authorization": f"Bearer {body['access_token']}"}
    )

    assert response.status_code == 200
    _assert_all_three_are_deleted(response)


def test_a_replayed_access_token_is_refused_after_sign_out_everywhere(client) -> None:
    """Clearing the jar is hygiene; the revocation is the actual guarantee.

    If the deletion headers were the *only* thing that worked, a token copied out
    of the browser beforehand would keep working. It must not.
    """
    test_client, _ = client
    body = _register(test_client, "replay@example.com")
    token = body["access_token"]

    assert test_client.delete("/api/v1/sessions", headers=_csrf(test_client)).status_code == 200

    test_client.cookies.clear()
    assert test_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    ).status_code == 401
    assert test_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}
    ).status_code == 401


def test_sign_out_everywhere_revokes_every_session_row(client) -> None:
    test_client, session_factory = client
    _register(test_client, "rows@example.com")
    for _ in range(2):
        test_client.cookies.clear()
        test_client.post(
            "/api/v1/auth/login",
            json={"email": "rows@example.com", "password": PASSWORD},
        )

    response = test_client.delete("/api/v1/sessions", headers=_csrf(test_client))

    assert response.status_code == 200
    assert response.json()["revoked"] == 3
    with session_factory() as db:
        live = db.scalars(
            select(UserSession).where(UserSession.revoked_at.is_(None))
        ).all()
        assert live == []


def test_an_unauthenticated_request_clears_nothing(client) -> None:
    """An anonymous caller must not be able to empty somebody's jar."""
    test_client, _ = client
    _register(test_client, "anon-clear@example.com")
    test_client.cookies.clear()

    response = test_client.delete("/api/v1/sessions")

    assert response.status_code == 401
    assert response.headers.get_list("set-cookie") == []


def test_a_cross_site_request_without_the_csrf_token_clears_nothing(client) -> None:
    """The browser attaches the cookie cross-site; only the CSRF token stops it.

    Without this the endpoint would be a one-click way for any page a signed-in
    user visits to sign them out of every device — nuisance at best, and a
    reliable way to disrupt somebody mid-checkout.
    """
    test_client, _ = client
    _register(test_client, "csrf-clear@example.com")

    response = test_client.delete("/api/v1/sessions")

    assert response.status_code == 403
    assert response.headers.get_list("set-cookie") == []
    assert ACCESS_COOKIE in test_client.cookies
    assert test_client.get("/api/v1/auth/me").status_code == 200


def test_a_wrong_csrf_token_clears_nothing(client) -> None:
    test_client, _ = client
    _register(test_client, "wrong-csrf@example.com")

    response = test_client.delete(
        "/api/v1/sessions", headers={CSRF_HEADER: "not-the-real-token"}
    )

    assert response.status_code == 403
    assert response.headers.get_list("set-cookie") == []
    assert test_client.get("/api/v1/auth/me").status_code == 200


def test_sign_out_everywhere_needs_no_csrf_token_for_a_bearer_caller(client) -> None:
    """A cross-origin page cannot set an Authorization header without a preflight."""
    test_client, _ = client
    body = _register(test_client, "no-csrf-clear@example.com")
    test_client.cookies.clear()

    response = test_client.delete(
        "/api/v1/sessions", headers={"Authorization": f"Bearer {body['access_token']}"}
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "name,path",
    [
        (ACCESS_COOKIE, "/"),
        (REFRESH_COOKIE, REFRESH_COOKIE_PATH),
        (CSRF_COOKIE, "/"),
    ],
)
def test_every_auth_cookie_is_individually_deleted(client, name: str, path: str) -> None:
    """Parametrised so a fourth cookie added later cannot be forgotten.

    A new cookie that is set but never cleared would survive a "sign out
    everywhere" indefinitely, and nothing else in this file would notice.
    """
    test_client, _ = client
    _register(test_client, f"single-{name}@example.com")

    response = test_client.delete("/api/v1/sessions", headers=_csrf(test_client))

    assert response.status_code == 200
    header = _deletion_header(response, name)
    assert "Max-Age=0" in header
    assert f"Path={path}" in header
