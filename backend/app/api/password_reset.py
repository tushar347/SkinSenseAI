from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import DbSession
from backend.app.auth import hash_password, hash_refresh_token
from backend.app.db.models import PasswordResetToken, User


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class ResetRequest(BaseModel):
    email: str


class ResetConfirm(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


@router.post("/forgot-password")
def forgot_password(payload: ResetRequest, db: DbSession):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None:
        return {"success": True, "message": "If the account exists, a reset instruction has been prepared."}
    raw_token = token_urlsafe(32)
    db.add(PasswordResetToken(user_id=user.id, token_hash=hash_refresh_token(raw_token), expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=30)))
    db.commit()
    return {"success": True, "message": "Development-only reset token generated.", "reset_token": raw_token}


@router.post("/reset-password")
def reset_password(payload: ResetConfirm, db: DbSession):
    reset = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_refresh_token(payload.token), PasswordResetToken.used_at.is_(None)))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if reset is None or reset.expires_at < now:
        raise HTTPException(status_code=400, detail="Reset token is invalid or expired")
    user = db.get(User, reset.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid")
    user.password_hash = hash_password(payload.password)
    reset.used_at = now
    db.commit()
    return {"success": True}