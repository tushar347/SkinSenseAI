"""Admin approval of seller applications.

Before this, `Seller.status` could never leave `PENDING` and nothing outside the
development seed ever granted the `SELLER` role, so "one user table, roles
customer/seller/admin" was true of the schema and false of the system: a real
person could apply and then wait forever. These tests pin the missing half —
approval grants the role, rejection withholds it, and both are recorded.
"""

import pytest
from sqlalchemy import select

from backend.app.api.rbac import ROLE_SELLER
from backend.app.auth import roles_for
from backend.app.db.models import AuditLog, Seller, User

PASSWORD = "password123"


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _admin(client, email: str = "approver@example.com") -> dict[str, str]:
    """Register, then grant ADMIN.

    The token issued at registration keeps working because role checks read the
    database rather than the token.
    """
    test_client, session_factory = client
    headers = _register(test_client, email)
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        from backend.app.auth import assign_role

        assign_role(db, user, "ADMIN")
        db.commit()
    return headers


def _apply(test_client, headers: dict, business_name: str = "Sample Shop") -> dict:
    response = test_client.post(
        "/api/v1/seller/apply", headers=headers, json={"business_name": business_name}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _roles(session_factory, email: str) -> set[str]:
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        return roles_for(user)


# --- the gap this closes --------------------------------------------------------


def test_an_application_starts_pending(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "applicant@example.com")
    assert _apply(test_client, headers)["status"] == "PENDING"


def test_a_pending_seller_cannot_list_products(client) -> None:
    """The gate that makes approval mean something."""
    test_client, _ = client
    headers = _register(test_client, "pending@example.com")
    _apply(test_client, headers)
    response = test_client.post(
        "/api/v1/seller/products", headers=headers, json={"product_id": "anything", "stock": 1}
    )
    assert response.status_code == 403


# --- approval -------------------------------------------------------------------


def test_approving_grants_the_seller_role(client) -> None:
    test_client, session_factory = client
    applicant = _register(test_client, "granted@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    assert ROLE_SELLER not in _roles(session_factory, "granted@example.com")

    admin = _admin(client, "admin-grant@example.com")
    assert test_client.post(
        f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={"reason": "looks real"}
    ).status_code == 200

    assert ROLE_SELLER in _roles(session_factory, "granted@example.com")


def test_approving_marks_the_application_approved(client) -> None:
    test_client, session_factory = client
    applicant = _register(test_client, "marked@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-marked@example.com")
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={})
    with session_factory() as db:
        assert db.get(Seller, seller_id).status == "APPROVED"


def test_an_approved_seller_can_read_their_listings(client) -> None:
    """The route that a pending seller is refused is open to an approved one."""
    test_client, _ = client
    applicant = _register(test_client, "listing@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-listing@example.com")
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={})
    assert test_client.get("/api/v1/seller/products", headers=applicant).status_code == 200


def test_approving_twice_is_idempotent(client) -> None:
    """A double-clicked button must not create a second role row."""
    test_client, session_factory = client
    applicant = _register(test_client, "twice@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-twice@example.com")
    for _ in range(2):
        assert test_client.post(
            f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={}
        ).status_code == 200
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == "twice@example.com"))
        assert sum(1 for a in user.roles if a.role and a.role.name == ROLE_SELLER) == 1


def test_approval_writes_an_audit_row(client) -> None:
    test_client, session_factory = client
    applicant = _register(test_client, "audited@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-audited@example.com")
    test_client.post(
        f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={"reason": "documents checked"}
    )
    with session_factory() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.action == "SELLER_APPROVED"))
    assert row is not None
    assert row.entity_id == seller_id
    assert row.details["reason"] == "documents checked"


# --- rejection ------------------------------------------------------------------


def test_rejecting_marks_the_application_rejected(client) -> None:
    test_client, session_factory = client
    applicant = _register(test_client, "refused@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-refused@example.com")
    assert test_client.post(
        f"/api/v1/admin/sellers/{seller_id}/reject", headers=admin, json={"reason": "no trade licence"}
    ).status_code == 200
    with session_factory() as db:
        assert db.get(Seller, seller_id).status == "REJECTED"


def test_rejecting_does_not_grant_the_role(client) -> None:
    test_client, session_factory = client
    applicant = _register(test_client, "nogrant@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-nogrant@example.com")
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/reject", headers=admin, json={})
    assert ROLE_SELLER not in _roles(session_factory, "nogrant@example.com")


def test_rejection_writes_its_own_audit_action(client) -> None:
    """A refusal is as worth recording as an approval."""
    test_client, session_factory = client
    applicant = _register(test_client, "refusal-log@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-refusal-log@example.com")
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/reject", headers=admin, json={})
    with session_factory() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "SELLER_REJECTED")) is not None


def test_rejecting_an_approved_seller_still_blocks_listing(client) -> None:
    """The role is not removed on rejection — an admin may hold it for other
    reasons — but listing is gated on `status`, so a rejected seller is still
    refused. This is the property that makes leaving the role alone safe."""
    test_client, _ = client
    applicant = _register(test_client, "revoked@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, "admin-revoked@example.com")
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={})
    test_client.post(f"/api/v1/admin/sellers/{seller_id}/reject", headers=admin, json={})
    response = test_client.post(
        "/api/v1/seller/products", headers=applicant, json={"product_id": "anything", "stock": 1}
    )
    assert response.status_code == 403


# --- who may decide ------------------------------------------------------------


def test_a_customer_cannot_approve_a_seller(client) -> None:
    test_client, _ = client
    applicant = _register(test_client, "victim@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    attacker = _register(test_client, "attacker@example.com")
    assert test_client.post(
        f"/api/v1/admin/sellers/{seller_id}/approve", headers=attacker, json={}
    ).status_code == 403


def test_an_unauthenticated_caller_cannot_approve_a_seller(client) -> None:
    test_client, _ = client
    applicant = _register(test_client, "anon-victim@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    # Registration also set an httpOnly access cookie on this client, so "no
    # credentials" has to mean no header *and* no cookie. Without the clear,
    # this request authenticates as the applicant and is correctly refused 403
    # for lacking the role — which would pass for the wrong reason.
    test_client.cookies.clear()
    assert test_client.post(f"/api/v1/admin/sellers/{seller_id}/approve", json={}).status_code == 401


def test_an_unknown_application_is_a_404(client) -> None:
    test_client, _ = client
    admin = _admin(client, "admin-unknown@example.com")
    assert test_client.post(
        "/api/v1/admin/sellers/no-such-seller/approve", headers=admin, json={}
    ).status_code == 404


def test_a_seller_cannot_list_the_applications(client) -> None:
    """Listing every applicant is an admin capability, not a seller one."""
    test_client, _ = client
    applicant = _register(test_client, "curious@example.com")
    _apply(test_client, applicant)
    assert test_client.get("/api/v1/admin/sellers", headers=applicant).status_code == 403


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_the_reason_is_length_limited(client, decision: str) -> None:
    test_client, _ = client
    applicant = _register(test_client, f"long-{decision}@example.com")
    seller_id = _apply(test_client, applicant)["id"]
    admin = _admin(client, f"admin-long-{decision}@example.com")
    response = test_client.post(
        f"/api/v1/admin/sellers/{seller_id}/{decision}",
        headers=admin,
        json={"reason": "x" * 501},
    )
    assert response.status_code == 422


# --- an applicant can read their own status ------------------------------------
#
# `GET /seller/profile` is gated on `SellerUser`, and the role is only granted on
# approval, so a PENDING applicant used to be refused by the server and could
# not read the status of the application they had just submitted. `GET
# /seller/application` closes that. These tests pin both halves: it works for a
# pending applicant, and it grants nothing beyond the caller's own row.


def test_a_pending_applicant_can_read_their_own_status(client) -> None:
    test_client, _ = client
    applicant = _register(test_client, "pending-reader@example.com")
    _apply(test_client, applicant, "Sample Shop")

    response = test_client.get("/api/v1/seller/application", headers=applicant)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applied"] is True
    assert body["status"] == "PENDING"
    assert body["business_name"] == "Sample Shop"


def test_a_pending_applicant_is_still_refused_by_the_seller_profile(client) -> None:
    """The role-gated route must keep refusing — that gate is not what was fixed."""
    test_client, _ = client
    applicant = _register(test_client, "still-refused@example.com")
    _apply(test_client, applicant)
    assert test_client.get("/api/v1/seller/profile", headers=applicant).status_code == 403


def test_the_application_endpoint_needs_authentication(client) -> None:
    """Requiring a session is what makes this safe; it is not a public read."""
    test_client, _ = client
    test_client.cookies.clear()
    assert test_client.get("/api/v1/seller/application").status_code == 401


def test_an_applicant_who_never_applied_gets_a_not_applied_answer(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "never-applied@example.com")
    body = test_client.get("/api/v1/seller/application", headers=headers).json()
    assert body == {
        "applied": False,
        "status": "NOT_APPLIED",
        "business_name": None,
        "created_at": None,
    }


def test_the_application_endpoint_only_ever_returns_the_callers_own_row(client) -> None:
    """Two applicants must never see each other's application."""
    test_client, _ = client
    first = _register(test_client, "own-row-a@example.com")
    second = _register(test_client, "own-row-b@example.com")
    _apply(test_client, first, "Shop A")
    _apply(test_client, second, "Shop B")

    assert (
        test_client.get("/api/v1/seller/application", headers=first).json()["business_name"]
        == "Shop A"
    )
    assert (
        test_client.get("/api/v1/seller/application", headers=second).json()["business_name"]
        == "Shop B"
    )


def test_an_approved_seller_reads_the_same_status_from_both_endpoints(client) -> None:
    """`/application` is a superset of what `/profile` says about status.

    Without this, a seller could see APPROVED on one page and PENDING on another.
    """
    test_client, _ = client
    applicant = _register(test_client, "both-endpoints@example.com")
    seller_id = _apply(test_client, applicant, "Sample Shop")["id"]
    admin = _admin(client, "admin-both-endpoints@example.com")
    assert (
        test_client.post(
            f"/api/v1/admin/sellers/{seller_id}/approve", headers=admin, json={}
        ).status_code
        == 200
    )

    from_profile = test_client.get("/api/v1/seller/profile", headers=applicant).json()
    from_application = test_client.get("/api/v1/seller/application", headers=applicant).json()
    assert from_profile["status"] == from_application["status"] == "APPROVED"
    assert from_application["applied"] is True


def test_the_application_endpoint_does_not_expose_other_sellers_fields(client) -> None:
    """The response is an explicit allow-list, not the ORM object.

    `seller_profile` returns the ORM row; this one must not, or a future column
    added to `Seller` would leak to every applicant automatically.
    """
    test_client, _ = client
    applicant = _register(test_client, "field-check@example.com")
    _apply(test_client, applicant)
    body = test_client.get("/api/v1/seller/application", headers=applicant).json()
    assert set(body) == {"applied", "id", "business_name", "status", "created_at"}
