"""Every privileged route must actually refuse a plain customer.

The route table is the source of truth: `required_roles_for` reads the role
dependency off each route, so a route that loses its gate fails this test rather
than silently becoming public. The public set is asserted explicitly, which
means adding a new unauthenticated route also fails here and has to be a
deliberate decision.

The checks drive real requests through the app with a customer token, so a role
gate that exists in the dependency tree but is bypassed at runtime is still
caught.
"""

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from backend.app.api.rbac import ALL_ROLES, required_roles_for, requires_authentication
from backend.app.auth import assign_role
from backend.app.db.models import User
from backend.app.main import app

# Endpoints that must stay unauthenticated, with the reason each one is safe.
PUBLIC_ROUTES = {
    ("GET", "/health"): "liveness probe",
    ("GET", "/api/v1/health"): "liveness probe",
    ("GET", "/api/v1/health/ready"): "readiness probe",
    ("GET", "/api/v1/products"): "public catalogue",
    ("GET", "/api/v1/products/{product_id}"): "public catalogue",
    ("GET", "/api/v1/ingredients"): "public reference data",
    ("GET", "/api/v1/ingredients/{ingredient_id}"): "public reference data",
    ("GET", "/api/v1/community/posts"): "public community feed",
    ("POST", "/api/v1/auth/register"): "account creation",
    ("POST", "/api/v1/auth/login"): "credential exchange",
    ("POST", "/api/v1/auth/login/2fa"): "second factor exchange; a challenge token is not a credential",
    ("POST", "/api/v1/auth/refresh"): "token rotation",
    ("POST", "/api/v1/auth/logout"): "revokes by token, needs no session",
    ("POST", "/api/v1/auth/forgot-password"): "reset request, generic response",
    ("POST", "/api/v1/auth/reset-password"): "reset by emailed token",
}

# Routes that require a session but no particular role.
#
# This class was previously invisible to every check in this file: such a route
# is not in the public set, and it is not in `PRIVILEGED`, so nothing asserted
# anything about it. `GET /api/v1/seller/application` was added into exactly
# that blind spot — it must be authenticated, and it must not be role-gated,
# because a PENDING applicant has no seller role yet. Declaring the set turns
# the next addition into a reviewed decision instead of a silent one.
#
# The property every entry must have: the route reads or writes **only the
# caller's own** rows, or is a capability any signed-in account may exercise.
# Anything that can touch another user's data, or that changes a role, money or
# an approval, belongs in a role-gated route instead.
AUTHENTICATED_ROUTES = {
    # Own account and profile.
    ("GET", "/api/v1/auth/me"): "own account",
    ("GET", "/api/v1/users/me"): "own account",
    ("PATCH", "/api/v1/users/me"): "own account",
    ("GET", "/api/v1/profile"): "own profile",
    ("PATCH", "/api/v1/profile"): "own profile",
    ("GET", "/api/v1/skin/profile"): "own skin profile",
    ("PUT", "/api/v1/skin/profile"): "own skin profile",
    # Own consent records; consent is per purpose and per user.
    ("GET", "/api/v1/consents"): "own consents",
    ("PUT", "/api/v1/consents/{consent_type}"): "own consents",
    # Own scans.
    ("POST", "/api/v1/skin/scan"): "creates a scan for the caller",
    ("GET", "/api/v1/skin/scans"): "own scans",
    ("GET", "/api/v1/skin/scans/{scan_id}"): "own scan",
    ("DELETE", "/api/v1/skin/scans/{scan_id}"): "own scan",
    # Reads only the bytes the caller uploaded; persists nothing and touches no
    # other account, so there is no privileged capability here for a role to
    # protect. It is gated on `SCAN_PROCESSING` consent instead, because it is
    # processing a photo of the caller's skin.
    ("POST", "/api/v1/skin/type"): "classifies a photo the caller uploaded; stores nothing",
    ("POST", "/api/v1/skin/concerns"): "identifies concerns in a photo the caller uploaded; stores nothing",
    # Reads only the bytes the caller uploaded; persists nothing and touches no
    # other account. Gated on `SCAN_PROCESSING` consent for the same reason the
    # other three photo routes are: it is processing a photo of the caller's skin.
    ("POST", "/api/v1/skin/lighting"): "measures lighting in a photo the caller uploaded; stores nothing",
    # Own product cabinet.
    ("GET", "/api/v1/my-products"): "own owned products",
    ("POST", "/api/v1/my-products"): "own owned products",
    ("DELETE", "/api/v1/my-products/{owned_id}"): "own owned products",
    # Derived from the caller's own profile and cabinet.
    ("GET", "/api/v1/routine"): "builds a routine from the caller's own cabinet and the knowledge base; stores nothing",
    ("POST", "/api/v1/scanner/inspect"): "inspects a photo the caller uploaded",
    # Reads the caller's own `SkinProfile` and either the public catalogue or
    # names the caller supplied; reads no image, calls no model, persists
    # nothing. Not consent-gated for the same reason: it creates no new
    # processing of personal data.
    ("POST", "/api/v1/products/suitability"): "weighs ingredients against the caller's own profile; stores nothing",
    # Reads the caller's own `SkinProfile` and `OwnedProduct` rows plus the
    # public catalogue; reads no image, calls no model, persists nothing. Not
    # consent-gated for the same reason as suitability: it creates no new
    # processing of personal data.
    ("GET", "/api/v1/recommendations"): "sorts the public catalogue against the caller's own profile and cabinet; stores nothing",
    # Own cart and orders.
    ("GET", "/api/v1/marketplace/cart"): "own cart",
    ("POST", "/api/v1/marketplace/cart/items"): "own cart",
    ("DELETE", "/api/v1/marketplace/cart/items/{item_id}"): "own cart",
    ("POST", "/api/v1/marketplace/checkout"): "own cart",
    ("GET", "/api/v1/marketplace/orders"): "own orders",
    # Posting is open to any signed-in account; moderation is role-gated.
    ("POST", "/api/v1/community/posts"): "posting is open to signed-in accounts",
    ("POST", "/api/v1/community/posts/{post_id}/comments"): "commenting is open to signed-in accounts",
    ("POST", "/api/v1/community/posts/{post_id}/reports"): "anyone may report a post",
    # Own notifications.
    ("GET", "/api/v1/notifications"): "own notifications",
    ("GET", "/api/v1/notifications/preferences"): "own notification preferences",
    # Seller application: readable by the applicant, who has no seller role yet.
    ("GET", "/api/v1/seller/application"): "own application; the role arrives only on approval",
    ("POST", "/api/v1/seller/apply"): "any account may apply to become a seller",
    # Own data rights.
    ("GET", "/api/v1/account/export"): "own data export",
    ("DELETE", "/api/v1/account"): "own account deletion",
    # Own sessions.
    ("GET", "/api/v1/sessions"): "own sessions",
    ("DELETE", "/api/v1/sessions/{session_id}"): "own sessions",
    ("DELETE", "/api/v1/sessions"): "own sessions",
    # Own second factor. Enabling is role-gated; disabling and regenerating are
    # deliberately not, so a demoted seller is never stranded with a credential
    # they cannot remove.
    ("GET", "/api/v1/two-factor/status"): "own second factor",
    ("POST", "/api/v1/two-factor/disable"): "own second factor; not role-gated so a demoted seller is not stranded",
    ("POST", "/api/v1/two-factor/recovery-codes"): "own second factor",
    # Own contact verification.
    ("GET", "/api/v1/verification/status"): "own verification state",
    ("POST", "/api/v1/verification/email/send"): "own address only; takes no address from the body",
    ("POST", "/api/v1/verification/phone/send"): "own number only",
    ("POST", "/api/v1/verification/confirm"): "own verification code",
    # Regional, not per-user data.
    ("GET", "/api/v1/weather"): "regional weather, not user data",
    # Own data only: the agent reads the caller's scans, cabinet, routine and
    # skin profile, and every read is scoped by the user id the server passes —
    # never by anything in the request body.
    ("POST", "/api/v1/agent/ask"): "reads only the caller's own rows",
}

# A concrete value for every path parameter, so the route matches before any 404.
# A parameter missing from this map leaves the placeholder in the path, the route
# does not match, and the refusal test would see a 404 — which is why adding a
# parameterised privileged route without adding it here fails the suite.
_PATH_SAMPLES = {
    "scan_id": "missing-scan",
    "product_id": "missing-product",
    "owned_id": "missing-owned",
    "model_id": "missing-model",
    "ingredient_id": "missing-ingredient",
    "item_id": "missing-item",
    "post_id": "missing-post",
    "seller_id": "missing-seller",
    "user_id": "missing-user",
    "consent_type": "SCAN_PROCESSING",
}


def _routes():
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            yield method, route


def _privileged():
    for method, route in _routes():
        roles = required_roles_for(route.dependant)
        if roles:
            yield method, route, roles


def _concrete_path(path: str) -> str:
    for name, value in _PATH_SAMPLES.items():
        path = path.replace("{" + name + "}", value)
    return path


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": "password123"}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


PRIVILEGED = [(method, route.path) for method, route, _ in _privileged()]


def test_public_route_set_is_exactly_as_declared() -> None:
    found = {
        (method, route.path)
        for method, route in _routes()
        if not required_roles_for(route.dependant)
        and not requires_authentication(route.dependant)
    }
    assert found == set(PUBLIC_ROUTES), (
        "The unauthenticated surface changed. Add the route to PUBLIC_ROUTES "
        "with a reason, or gate it.\n"
        f"undeclared: {sorted(found - set(PUBLIC_ROUTES))}\n"
        f"declared but gone: {sorted(set(PUBLIC_ROUTES) - found)}"
    )


def test_authenticated_but_not_role_gated_routes_are_declared() -> None:
    """Every route that needs a session but no particular role must be listed.

    This is the gap `PUBLIC_ROUTES` cannot see. A route that only requires
    authentication is invisible to both existing checks: it is not in the public
    set, and it is not in `PRIVILEGED`, so nothing asserts anything about it.
    `GET /api/v1/seller/application` was added exactly there — it must be
    authenticated, and it must not be role-gated, because a PENDING applicant
    has no seller role yet.

    Declaring the set makes the next such route a deliberate decision rather
    than a silent one: adding a route to this class fails here until it is
    listed with a reason.
    """
    found = {
        (method, route.path)
        for method, route in _routes()
        if not required_roles_for(route.dependant)
        and requires_authentication(route.dependant)
    }
    assert found == set(AUTHENTICATED_ROUTES), (
        "The authenticated-but-not-role-gated surface changed. Add the route to "
        "AUTHENTICATED_ROUTES with a reason, or gate it with a role.\n"
        f"undeclared: {sorted(found - set(AUTHENTICATED_ROUTES))}\n"
        f"declared but gone: {sorted(set(AUTHENTICATED_ROUTES) - found)}"
    )


def test_discovery_actually_found_privileged_routes() -> None:
    """Guards against this file passing because it found nothing to check."""
    assert len(PRIVILEGED) >= 15


def test_every_path_parameter_has_a_sample() -> None:
    """A privileged route with an unmapped parameter would answer 404 to the
    customer, and `test_customer_is_refused_by_every_privileged_route` accepts
    only 401/403/405/422 — so the refusal test would fail. Assert the invariant
    here so the failure names the missing parameter instead of the status code.

    Only privileged routes are checked, because only those are driven by the
    refusal test. A route that merely requires authentication (`/sessions/{id}`)
    is not reached by it and its parameters do not matter here.
    """
    for _method, route, _roles in _privileged():
        for parameter in route.dependant.path_params:
            assert parameter.name in _PATH_SAMPLES, (
                f"{route.path} has path parameter '{parameter.name}' with no "
                "sample in _PATH_SAMPLES"
            )


def test_every_privileged_route_declares_known_roles() -> None:
    for method, route, roles in _privileged():
        assert roles <= ALL_ROLES, f"{method} {route.path} requires unknown roles {roles}"


@pytest.mark.parametrize("method,path", PRIVILEGED)
def test_customer_is_refused_by_every_privileged_route(client, method: str, path: str) -> None:
    """A plain customer token must never receive a success response.

    403 is the expected answer. 405 and 422 are accepted because a wrong method
    or an invalid body is also a refusal and says nothing about the gate; a 2xx
    or 404 would mean the route is reachable or absent, so both fail.
    """
    test_client, _ = client
    email = f"rbac{PRIVILEGED.index((method, path))}@example.com"
    headers = _register(test_client, email)
    response = test_client.request(method, _concrete_path(path), headers=headers, json={})
    assert response.status_code in (401, 403, 405, 422), (
        f"{method} {path} answered {response.status_code} to a plain customer"
    )


def test_admin_is_not_blocked_by_the_gate(client) -> None:
    """A gate that refuses everyone would pass the test above, so check the reverse."""
    test_client, session_factory = client
    headers = _register(test_client, "admin-check@example.com")
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "admin-check@example.com"))
        assign_role(db, user, "ADMIN")
        db.commit()
    assert test_client.get("/api/v1/admin/summary", headers=headers).status_code == 200


def test_customer_is_refused_by_admin_routes_directly(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "no-admin@example.com")
    assert test_client.get("/api/v1/admin/users", headers=headers).status_code == 403
    assert test_client.get("/api/v1/admin/audit", headers=headers).status_code == 403
    assert test_client.post("/api/v1/products", headers=headers, json={}).status_code == 403


def test_privileged_route_without_a_token_is_unauthorized(client) -> None:
    test_client, _ = client
    assert test_client.get("/api/v1/admin/summary").status_code == 401
    assert test_client.get("/api/v1/community/reports").status_code == 401


def test_role_requirement_rejects_an_unknown_role() -> None:
    from backend.app.api.rbac import require_roles

    with pytest.raises(ValueError):
        require_roles("SUPERUSER")
