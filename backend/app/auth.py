from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from argon2 import PasswordHasher
from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import Role, User, UserRole, UserSession
from backend.app.db.session import get_db


password_hasher = PasswordHasher()
settings = get_settings()
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except Exception:
        return False


def _token(subject: str, token_type: str, expires: timedelta, session_id: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": subject, "type": token_type, "sid": session_id, "jti": str(uuid4()), "iat": now, "exp": now + expires},
        settings.secret_key,
        algorithm=ALGORITHM,
    )


def create_access_token(user_id: str, session_id: str) -> str:
    return _token(user_id, "access", timedelta(minutes=30), session_id)


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def create_refresh_token(user_id: str, session_id: str) -> tuple[str, str]:
    token = _token(user_id, "refresh", timedelta(days=14), session_id)
    return token, hash_refresh_token(token)


def roles_for(user: User) -> set[str]:
    return {assignment.role.name for assignment in user.roles if assignment.role}


def _naive_utc_now() -> datetime:
    """UTC as a naive datetime, to match the `DateTime` columns.

    SQLite drops the offset from `DateTime(timezone=True)`, so comparing against
    an aware `datetime` raises; comparing against `datetime.utcnow()` would be
    correct but is deprecated. One helper keeps the convention in one place.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
    """Resolve the caller from a bearer header or an httpOnly access cookie.

    The `Authorization` header is still accepted so non-browser clients and the
    OpenAPI docs keep working; the cookie is what the web frontend uses.

    The token carries the session id (`sid`) it was minted for, and that session
    must still be live. Without this check a revoked session would keep working
    until its access token expired, which would make "log out all devices" and
    device revocation a promise rather than a mechanism.
    """
    from backend.app.api.cookies import read_access_token, verify_csrf

    credentials_error = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    token = read_access_token(request)
    if not token:
        raise credentials_error
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        if payload.get("type") != "access" or not payload.get("sub"):
            raise credentials_error
    except (JWTError, ValueError):
        raise credentials_error
    session_id = payload.get("sid")
    if not session_id:
        raise credentials_error
    session = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == payload["sub"],
            UserSession.revoked_at.is_(None),
        )
    )
    # An expired session is dead for every purpose, not just for refreshing.
    if session is None or session.expires_at < _naive_utc_now():
        raise credentials_error
    user = db.scalar(select(User).where(User.id == payload["sub"], User.is_active.is_(True)))
    if user is None:
        raise credentials_error
    # Exposed so routes can tell which session the caller is using without
    # decoding the token a second time.
    request.state.session_id = session.id
    # Only cookie-authenticated state-changing requests are exposed to CSRF.
    verify_csrf(request)
    return user


def require_role(*required_roles: str):
    def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if not roles_for(user).intersection(required_roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user
    return dependency


def find_or_create_role(db: Session, name: str) -> Role:
    """Return the role row for `name`, creating it if it does not exist.

    `Role.name` is unique, and two concurrent registrations both reach this
    function before either has committed, so both see `None` and both insert.
    The loser gets `IntegrityError: UNIQUE constraint failed: roles.name` and,
    before this was handled, a 500 for a request that had done nothing wrong.

    The recovery is to roll back and read the row the winner committed. That
    costs one extra round trip only on the losing path, and it is the same
    pattern the register endpoint uses for a duplicate email.
    """
    role = db.scalar(select(Role).where(Role.name == name))
    if role is not None:
        return role

    role = Role(name=name)
    db.add(role)
    try:
        db.flush()
    except IntegrityError:
        # Another transaction created it between the SELECT and the INSERT.
        # Roll back so the session is usable again, then re-read. If the row is
        # still missing the winner has not committed yet, and re-raising is
        # correct: inventing a role id would be worse than failing.
        db.rollback()
        role = db.scalar(select(Role).where(Role.name == name))
        if role is None:
            raise
    return role


def assign_role(db: Session, user: User, role_name: str) -> None:
    role = find_or_create_role(db, role_name)
    if not any(assignment.role_id == role.id for assignment in user.roles):
        user.roles.append(UserRole(role=role))