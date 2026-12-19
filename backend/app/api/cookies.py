"""Cookie-borne authentication and the CSRF protection it requires.

Tokens used to be returned in the JSON body and stored in `localStorage` by the
frontend. That made every token readable by any script on the page, so a single
XSS bug anywhere in the app — or in a dependency — would hand over both the
access and the 14-day refresh token.

This module moves them into `httpOnly` cookies, which JavaScript cannot read, and
adds the CSRF protection that cookie-borne auth makes necessary.

Design:

* **Access token cookie** — `httpOnly`, `SameSite=Lax`, short-lived (30 min).
* **Refresh token cookie** — `httpOnly`, `SameSite=Lax`, `Path` limited to the
  auth endpoints, 14 days. Scoping the path means it is not attached to every
  API call, only to `/api/v1/auth/refresh` and `/api/v1/auth/logout`.
* **CSRF token cookie** — deliberately **not** `httpOnly`, so the frontend can
  read it and echo it in `X-CSRF-Token`. Protection comes from the fact that a
  cross-origin page cannot read the cookie, not from secrecy of the value.
* **Bearer tokens still work.** The `Authorization` header is still accepted, so
  the existing tests, the OpenAPI docs and any future mobile client keep working.
  Cookie auth is used when no header is present.

`Secure` is set from `APP_ENV`: on in production, off in development so the flow
works over plain `http://localhost`.

TODO(M9): add `__Host-` prefixes once the deployment is HTTPS-only, which also
pins the cookie to an exact host and forbids a `Domain` attribute.
"""

from datetime import timedelta
from secrets import token_urlsafe

from fastapi import HTTPException, Request, Response, status

from backend.app.core.config import get_settings

ACCESS_COOKIE = "skinsense_access"
REFRESH_COOKIE = "skinsense_refresh"
CSRF_COOKIE = "skinsense_csrf"
CSRF_HEADER = "X-CSRF-Token"

# The refresh cookie is only sent to these paths, so it is not attached to every
# API request.
REFRESH_COOKIE_PATH = "/api/v1/auth"

ACCESS_MAX_AGE = int(timedelta(minutes=30).total_seconds())
REFRESH_MAX_AGE = int(timedelta(days=14).total_seconds())

# Methods that change state and therefore need a CSRF token.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _secure() -> bool:
    """Only require HTTPS cookies outside development.

    Setting `Secure` in development would make the cookie unusable over plain
    `http://localhost`, so the flag follows `APP_ENV`.
    """
    return not get_settings().is_development


def set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> str:
    """Attach the auth cookies and return the CSRF token that was set."""
    csrf_token = token_urlsafe(32)
    secure = _secure()
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        max_age=ACCESS_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=REFRESH_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )
    # Readable by the frontend on purpose: it must echo this value in a header.
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=REFRESH_MAX_AGE,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )
    return csrf_token


def clear_auth_cookies(response: Response) -> None:
    for name, path in (
        (ACCESS_COOKIE, "/"),
        (REFRESH_COOKIE, REFRESH_COOKIE_PATH),
        (CSRF_COOKIE, "/"),
    ):
        response.delete_cookie(name, path=path)


def read_access_token(request: Request) -> str | None:
    """Prefer the `Authorization` header, fall back to the cookie."""
    header = request.headers.get("Authorization")
    if header and header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(ACCESS_COOKIE)


def read_refresh_token(request: Request, body_token: str | None = None) -> str | None:
    """Prefer an explicitly supplied body token, fall back to the cookie.

    A body token is an explicit statement of intent by the caller, so it wins
    over whatever the browser happens to be holding. That matters for rotation:
    a client replaying an old token must get a rejection, not silently
    authenticate with the newer cookie it also carries.

    This is safe because a cross-origin page cannot send an `application/json`
    body without a CORS preflight the server controls, and `SameSite=Lax` already
    withholds the cookie from cross-site POSTs.
    """
    return body_token or request.cookies.get(REFRESH_COOKIE)


def using_cookie_auth(request: Request) -> bool:
    """True when this request authenticated via cookie rather than a header.

    CSRF is only a risk for cookie-authenticated requests: a browser attaches
    cookies automatically, but a cross-origin page cannot set an `Authorization`
    header without a CORS preflight that the server controls.
    """
    header = request.headers.get("Authorization")
    if header and header.lower().startswith("bearer "):
        return False
    return ACCESS_COOKIE in request.cookies


def verify_csrf(request: Request) -> None:
    """Enforce the double-submit cookie on unsafe, cookie-authenticated requests.

    No-op for safe methods, for requests with no access cookie, and for requests
    that authenticated with a bearer header.
    """
    if request.method not in UNSAFE_METHODS:
        return
    if not using_cookie_auth(request):
        return
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get(CSRF_HEADER)
    if not cookie_token or not header_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token is missing. Send the X-CSRF-Token header.",
        )
    # Compare in constant time so a wrong token cannot be discovered by timing.
    from hmac import compare_digest

    if not compare_digest(cookie_token, header_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token is invalid")


__all__ = [
    "ACCESS_COOKIE",
    "ACCESS_MAX_AGE",
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "REFRESH_COOKIE",
    "REFRESH_COOKIE_PATH",
    "REFRESH_MAX_AGE",
    "UNSAFE_METHODS",
    "clear_auth_cookies",
    "read_access_token",
    "read_refresh_token",
    "set_auth_cookies",
    "using_cookie_auth",
    "verify_csrf",
]
