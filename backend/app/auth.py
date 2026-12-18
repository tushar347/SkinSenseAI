from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from argon2 import PasswordHasher
from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy import select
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


def _token(subject: str, token_type: str, expires: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": subject, "type": token_type, "jti": str(uuid4()), "iat": now, "exp": now + expires}, settings.secret_key, algorithm=ALGORITHM)


def create_access_token(user_id: str) -> str:
    return _token(user_id, "access", timedelta(minutes=30))


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def create_refresh_token(user_id: str) -> tuple[str, str]:
    token = _token(user_id, "refresh", timedelta(days=14))
    return token, hash_refresh_token(token)


def roles_for(user: User) -> set[str]:
    return {assignment.role.name for assignment in user.roles if assignment.role}


def get_current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
    """Resolve the caller from a bearer header or an httpOnly access cookie.

    The `Authorization` header is still accepted so non-browser clients and the
    OpenAPI docs keep working; the cookie is what the web frontend uses.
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
        user = db.scalar(select(User).where(User.id == payload["sub"], User.is_active.is_(True)))
    except (JWTError, ValueError):
        raise credentials_error
    if user is None:
        raise credentials_error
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
    role = db.scalar(select(Role).where(Role.name == name))
    if role is None:
        role = Role(name=name)
        db.add(role)
        db.flush()
    return role


def assign_role(db: Session, user: User, role_name: str) -> None:
    role = find_or_create_role(db, role_name)
    if not any(assignment.role_id == role.id for assignment in user.roles):
        user.roles.append(UserRole(role=role))