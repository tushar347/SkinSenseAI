"""Role vocabulary and the shared role dependencies.

Before this module each router carried its own role check: `require_admin` in
`api/admin.py`, a second `require_admin` in `api/model_registry.py`,
`check_researcher` in `api/research.py`, `require_seller` in `seller/routes.py`,
an inline `roles_for(...)` intersection in `api/routes.py` and another in
`community/routes.py`. Six places to keep in sync, and no way to tell from the
route table which endpoints are privileged.

Role requirements are now FastAPI dependencies, so they appear in the OpenAPI
schema and can be discovered by a test. Each dependency carries a
`required_roles` attribute that `tests/test_rbac.py` reads to prove that every
privileged route really is gated and that a plain customer cannot reach it.

`require_role` in `backend/app/auth.py` is the older factory and is unused;
TODO(M1): fold it into this module or remove it once no caller remains.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, status

from backend.app.auth import get_current_user, roles_for
from backend.app.db.models import User


# Role vocabulary. `USER` is the customer role assigned at registration.
ROLE_CUSTOMER = "USER"
ROLE_SELLER = "SELLER"
ROLE_MODERATOR = "MODERATOR"
ROLE_RESEARCHER = "RESEARCHER"
ROLE_STAFF = "STAFF"
ROLE_ADMIN = "ADMIN"
ROLE_OWNER = "OWNER"

ALL_ROLES = frozenset(
    {
        ROLE_CUSTOMER,
        ROLE_SELLER,
        ROLE_MODERATOR,
        ROLE_RESEARCHER,
        ROLE_STAFF,
        ROLE_ADMIN,
        ROLE_OWNER,
    }
)

# OWNER is a superset of ADMIN everywhere: it is the account that can never be
# locked out of its own administration.
ADMIN_ROLES = (ROLE_ADMIN, ROLE_OWNER)
SELLER_ROLES = (ROLE_SELLER, ROLE_ADMIN, ROLE_OWNER)
RESEARCH_ROLES = (ROLE_RESEARCHER, ROLE_ADMIN, ROLE_OWNER)
MODERATOR_ROLES = (ROLE_MODERATOR, ROLE_ADMIN, ROLE_OWNER)
STAFF_ROLES = (ROLE_STAFF, ROLE_ADMIN, ROLE_OWNER)


def has_any_role(user: User, *allowed: str) -> bool:
    return bool(roles_for(user).intersection(allowed))


def require_roles(*allowed: str):
    """Build a dependency that admits only users holding one of `allowed`.

    The returned callable exposes `required_roles` so tests and tooling can read
    the requirement off the route without re-parsing the source.
    """
    allowed_set = frozenset(allowed)
    unknown = allowed_set - ALL_ROLES
    if unknown:
        raise ValueError(f"Unknown role(s) in requirement: {sorted(unknown)}")

    def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if not roles_for(user).intersection(allowed_set):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return user

    dependency.required_roles = allowed_set
    return dependency


AdminUser = Annotated[User, Depends(require_roles(*ADMIN_ROLES))]
SellerUser = Annotated[User, Depends(require_roles(*SELLER_ROLES))]
ResearchUser = Annotated[User, Depends(require_roles(*RESEARCH_ROLES))]
ModeratorUser = Annotated[User, Depends(require_roles(*MODERATOR_ROLES))]
StaffUser = Annotated[User, Depends(require_roles(*STAFF_ROLES))]
AnyRoleUser = Annotated[User, Depends(require_roles(*ALL_ROLES))]


def required_roles_for(dependant) -> frozenset[str] | None:
    """Return the role requirement declared on a route dependency tree, if any.

    Walks sub-dependencies so a role gate nested under another dependency is
    still found. Returns None for routes that only require authentication.
    """
    for sub in getattr(dependant, "dependencies", []) or []:
        roles = getattr(sub.call, "required_roles", None)
        if roles is not None:
            return frozenset(roles)
        nested = required_roles_for(sub)
        if nested is not None:
            return nested
    return None


def requires_authentication(dependant) -> bool:
    """True when the route resolves `get_current_user` anywhere in its tree."""
    for sub in getattr(dependant, "dependencies", []) or []:
        if sub.call is get_current_user:
            return True
        if requires_authentication(sub):
            return True
    return False


__all__ = [
    "ADMIN_ROLES",
    "ALL_ROLES",
    "AdminUser",
    "AnyRoleUser",
    "MODERATOR_ROLES",
    "ModeratorUser",
    "RESEARCH_ROLES",
    "ResearchUser",
    "ROLE_ADMIN",
    "ROLE_CUSTOMER",
    "ROLE_MODERATOR",
    "ROLE_OWNER",
    "ROLE_RESEARCHER",
    "ROLE_SELLER",
    "ROLE_STAFF",
    "SELLER_ROLES",
    "STAFF_ROLES",
    "SellerUser",
    "StaffUser",
    "has_any_role",
    "require_roles",
    "required_roles_for",
    "requires_authentication",
]
