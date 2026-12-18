"""Local password recovery.

The reset token is delivered through a sender adapter and is **never** returned
in an HTTP response. `ConsoleResetSender` is the default and only prints the
token when `APP_ENV=development`, so a developer can complete the flow locally.
Tests capture the token through `set_reset_sender`, not through the response.

TODO(M8): add an email adapter selected by env, and fail closed when APP_ENV is
not development and no real sender is configured.
"""

import logging
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.auth import hash_password, hash_refresh_token
from backend.app.core.config import get_settings
from backend.app.db.models import PasswordResetToken, User, UserSession

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

RESET_TOKEN_TTL_MINUTES = 30
GENERIC_MESSAGE = "If the account exists, a reset instruction has been sent."

logger = logging.getLogger("skinsense.auth")


class ResetRequest(BaseModel):
    email: str


class ResetConfirm(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


class ConsoleResetSender:
    """Development sender.

    Prints the token to stdout only in development. Outside development it
    refuses to emit the token at all, so a misconfigured deployment fails
    visibly instead of silently dropping resets.
    """

    def send(self, email: str, token: str) -> None:
        if get_settings().app_env != "development":
            logger.error(
                "password reset requested for %s but no sender is configured; "
                "the token was discarded",
                email,
            )
            return
        print(f"[development only] password reset token for {email}: {token}", flush=True)


_sender: ConsoleResetSender = ConsoleResetSender()


def set_reset_sender(sender) -> None:
    """Override the sender. Used by tests to capture the token."""
    global _sender
    _sender = sender


def get_reset_sender():
    return _sender


@router.post("/forgot-password")
def forgot_password(payload: ResetRequest, request: Request, db: DbSession):
    rate_limit_check("auth_forgot_password", client_key(request))
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None:
        # Identical response for unknown accounts, so this cannot enumerate emails.
        return {"success": True, "message": GENERIC_MESSAGE}
    raw_token = token_urlsafe(32)
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_token),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
            + timedelta(minutes=RESET_TOKEN_TTL_MINUTES),
        )
    )
    db.commit()
    get_reset_sender().send(user.email, raw_token)
    return {"success": True, "message": GENERIC_MESSAGE}


@router.post("/reset-password")
def reset_password(payload: ResetConfirm, request: Request, db: DbSession):
    rate_limit_check("auth_reset_password", client_key(request))
    reset = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_refresh_token(payload.token),
            PasswordResetToken.used_at.is_(None),
        )
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if reset is None or reset.expires_at < now:
        raise HTTPException(status_code=400, detail="Reset token is invalid or expired")
    user = db.get(User, reset.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid")
    user.password_hash = hash_password(payload.password)
    reset.used_at = now
    # A password change must invalidate every existing session, otherwise a
    # stolen refresh token survives the reset.
    for session in db.scalars(
        select(UserSession).where(
            UserSession.user_id == user.id, UserSession.revoked_at.is_(None)
        )
    ).all():
        session.revoked_at = now
    db.commit()
    return {"success": True}
