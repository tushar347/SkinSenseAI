"""Optional TOTP two-factor authentication.

Two-factor is opt-in and off by default, so turning it on can never lock out an
existing account. Only the roles that hold real power — seller, admin, owner —
may enable it; a customer account cannot, which keeps the support burden of lost
authenticator apps away from the majority of users.

The guarantee this module exists to keep: **a password alone must never produce
tokens for an account that has a confirmed second factor.** `/auth/login`
verifies the password and then returns a short-lived challenge instead of a
session. Only `POST /auth/login/2fa`, which requires a valid code, mints tokens.

Design notes:

* The secret is Fernet-encrypted before it is written (`core/crypto.py`). A
  database leak must not be a complete 2FA bypass.
* `enabled` stays false until the user proves they registered the secret by
  sending a valid code, so nobody can lock themselves out with a QR they never
  scanned.
* A used code cannot be replayed inside its 30-second step (`last_used_step`).
  A 6-digit code stays valid for the whole step, so without this a code seen in
  transit could be reused.
* Recovery codes are stored as SHA-256 hashes and are single use.
* The secret is never logged, never written to the audit log and never exported.
"""

import hmac
import logging
from datetime import datetime, timedelta, timezone
from secrets import choice
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.audit import record as record_audit
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.rbac import SELLER_ROLES, AdminUser, SellerUser, has_any_role
from backend.app.auth import ALGORITHM, hash_refresh_token, verify_password
from backend.app.core.config import get_settings
from backend.app.core.crypto import DecryptionError, decrypt, encrypt
from backend.app.core.totp import DIGITS, PERIOD, generate_secret, matched_step, provisioning_uri
from backend.app.db.models import TwoFactorCredential, User, UserSession

router = APIRouter(prefix="/api/v1/two-factor", tags=["two-factor"])

settings = get_settings()
logger = logging.getLogger("skinsense.two_factor")

ISSUER = "SkinSense AI"
CHALLENGE_TYPE = "2fa_challenge"
# Long enough to open an authenticator app and type a code, short enough that a
# stolen challenge token is worthless by the time it is brute-forced.
CHALLENGE_TTL_SECONDS = 300
RECOVERY_CODE_COUNT = 10

# Unambiguous alphabet: no 0/O, no 1/I/L. A recovery code is typed by hand from
# a printed page, and these are the characters people misread.
_RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_RECOVERY_GROUPS = (5, 5)

INVALID_CODE = "Invalid authentication code"


def _now() -> datetime:
    """UTC as a naive datetime, to match the `DateTime` columns on SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --- credential access ----------------------------------------------------------


def credential_for(db, user_id: str) -> TwoFactorCredential | None:
    return db.scalar(select(TwoFactorCredential).where(TwoFactorCredential.user_id == user_id))


def second_factor_required(db, user_id: str) -> bool:
    """True when this account must present a second factor to sign in.

    Only a **confirmed** credential counts: a pending setup that was never
    verified must not gate anything, otherwise a half-finished setup would lock
    the user out of their own account.

    Fails closed when the stored secret cannot be decrypted — that happens if
    `SECRET_KEY` was rotated. Refusing the login is the safe answer; an
    administrator can clear the credential with `POST /admin-reset/{user_id}`.
    """
    credential = credential_for(db, user_id)
    if credential is None or not credential.enabled:
        return False
    try:
        decrypt(credential.secret_ciphertext)
    except DecryptionError:
        logger.error(
            "two-factor secret for user %s cannot be decrypted with the current SECRET_KEY; "
            "refusing the login rather than bypassing the second factor",
            user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Two-factor authentication could not be verified. Contact an administrator.",
        )
    return True


# --- challenge tokens -----------------------------------------------------------


def create_challenge(user_id: str) -> str:
    """A short-lived token proving the password step succeeded.

    It carries `type: "2fa_challenge"`, so it can never be mistaken for an
    access or refresh token — `get_current_user` and `/auth/refresh` both check
    the type.
    """
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": user_id,
            "type": CHALLENGE_TYPE,
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )


def decode_challenge(token: str) -> str:
    """Return the user id behind a challenge token, or refuse."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The sign-in challenge is invalid or has expired. Sign in again.",
        )
    if payload.get("type") != CHALLENGE_TYPE or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The sign-in challenge is invalid or has expired. Sign in again.",
        )
    return payload["sub"]


# --- factor verification --------------------------------------------------------


def _match_step(secret: str, code: str, at: float | None) -> int | None:
    """The time step a TOTP code matches, or None.

    Delegates to `core.totp.matched_step` so the constant-time comparison and
    the window live in exactly one place, next to the code the RFC vectors test.
    """
    return matched_step(secret, code, at=at)


def normalise_recovery_code(code: str) -> str:
    """Uppercase and drop separators, so `abcde-fghij` and `ABCDE FGHIJ` agree."""
    return (code or "").upper().replace(" ", "").replace("-", "").strip()


def _new_recovery_code() -> str:
    length = sum(_RECOVERY_GROUPS)
    raw = "".join(choice(_RECOVERY_ALPHABET) for _ in range(length))
    parts, start = [], 0
    for size in _RECOVERY_GROUPS:
        parts.append(raw[start : start + size])
        start += size
    return "-".join(parts)


def _issue_recovery_codes(credential: TwoFactorCredential) -> list[str]:
    """Replace the stored hashes with a fresh set and return the plaintext once."""
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    credential.recovery_code_hashes = [hash_refresh_token(normalise_recovery_code(code)) for code in codes]
    return codes


def verify_second_factor(
    db,
    credential: TwoFactorCredential,
    code: str,
    at: float | None = None,
    consume: bool = True,
) -> str:
    """Check a TOTP code or a recovery code. Returns the method that matched.

    `consume=True` (the default, used by every sign-in and every security
    change) records the step so the same code cannot be replayed inside its
    30-second window, and burns a recovery code. `consume=False` only proves
    possession: confirming a setup must not spend the step, otherwise a user who
    confirms and then signs in within the same 30 seconds would be locked out of
    a code they never used.

    Mutates the credential when `consume` is true but does not commit: the
    caller owns the transaction. Raises 401 when nothing matches.
    """
    try:
        secret = decrypt(credential.secret_ciphertext)
    except DecryptionError as exc:
        logger.error("stored two-factor secret could not be decrypted: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Two-factor authentication could not be verified. Contact an administrator.",
        )

    matched = _match_step(secret, code, at)
    if matched is not None:
        if credential.last_used_step is not None and matched <= credential.last_used_step:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="That code has already been used. Wait for the next one.",
            )
        if consume:
            credential.last_used_step = matched
        return "totp"

    digest = hash_refresh_token(normalise_recovery_code(code))
    stored = list(credential.recovery_code_hashes or [])
    found = False
    for candidate in stored:
        # No early exit, so a wrong code costs the same as a right one.
        found |= hmac.compare_digest(candidate, digest)
    if found:
        if consume:
            credential.recovery_code_hashes = [item for item in stored if not hmac.compare_digest(item, digest)]
        return "recovery"

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CODE)


# --- request bodies -------------------------------------------------------------


class PasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class CodeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class DisableRequest(PasswordRequest):
    """Disabling is a downgrade, so it needs the password *and* a live factor."""

    code: str = Field(min_length=1, max_length=32)


# --- routes ---------------------------------------------------------------------


@router.get("/status")
def two_factor_status(user: CurrentUser, db: DbSession):
    """What the caller has, and whether they are allowed to turn it on at all."""
    credential = credential_for(db, user.id)
    enabled = bool(credential and credential.enabled)
    return {
        "available": has_any_role(user, *SELLER_ROLES),
        "enabled": enabled,
        "confirmed_at": credential.confirmed_at.isoformat() if enabled and credential.confirmed_at else None,
        "recovery_codes_remaining": len(credential.recovery_code_hashes or []) if enabled else 0,
    }


@router.post("/setup")
def begin_setup(payload: PasswordRequest, user: SellerUser, db: DbSession):
    """Mint a secret and return it once, for the user to register in an app.

    The password is required because enabling a second factor is a security
    change: a stolen access token must not be enough to start one.

    Nothing is enforced yet. `enabled` stays false until `POST /confirm`, so a
    user who never scans the code is not locked out.
    """
    rate_limit_check("auth_2fa_setup", client_key(user_id=user.id))
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is incorrect")

    credential = credential_for(db, user.id)
    if credential is not None and credential.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Two-factor authentication is already enabled. Disable it first.",
        )

    secret = generate_secret()
    if credential is None:
        credential = TwoFactorCredential(user_id=user.id, secret_ciphertext=encrypt(secret))
        db.add(credential)
    else:
        # A restarted setup replaces the pending secret entirely, so a code
        # generated from the abandoned QR cannot confirm the new one.
        credential.secret_ciphertext = encrypt(secret)
        credential.confirmed_at = None
        credential.recovery_code_hashes = []
        credential.last_used_step = None
    db.commit()

    return {
        "secret": secret,
        "provisioning_uri": provisioning_uri(secret, user.email, ISSUER),
        "issuer": ISSUER,
        "digits": DIGITS,
        "period": PERIOD,
        "note": "Add this to an authenticator app, then confirm with a code. "
        "Two-factor is not enforced until you confirm.",
    }


@router.post("/confirm")
def confirm_setup(payload: CodeRequest, user: SellerUser, db: DbSession):
    """Prove the secret was registered, then switch the factor on.

    Recovery codes are generated here rather than at setup, so they only exist
    once the factor is real. They are shown once and stored only as hashes.
    """
    rate_limit_check("auth_2fa_verify", client_key(user_id=user.id))
    credential = credential_for(db, user.id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Start the setup first")
    if credential.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Two-factor authentication is already enabled")

    # `consume=False`: proving the secret was registered must not spend the step,
    # or a user who confirms and signs in within the same 30 seconds would be
    # refused a code they never used.
    verify_second_factor(db, credential, payload.code, consume=False)
    codes = _issue_recovery_codes(credential)
    credential.enabled = True
    credential.confirmed_at = _now()
    record_audit(
        db,
        action="TWO_FACTOR_ENABLED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"method": "totp", "recovery_codes": len(codes)},
    )
    db.commit()
    return {
        "success": True,
        "enabled": True,
        "recovery_codes": codes,
        "note": "Store these recovery codes somewhere safe. Each one works once and "
        "they are the only way in if you lose your authenticator.",
    }


@router.post("/disable")
def disable(payload: DisableRequest, user: CurrentUser, db: DbSession):
    """Turn the second factor off. Needs the password and a live factor.

    Not role-gated on purpose: a seller who has been demoted to customer still
    holds a credential, and refusing to let them remove it would strand them.
    """
    rate_limit_check("auth_2fa_disable", client_key(user_id=user.id))
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is incorrect")
    credential = credential_for(db, user.id)
    if credential is None or not credential.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Two-factor authentication is not enabled")

    verify_second_factor(db, credential, payload.code)
    db.delete(credential)
    record_audit(
        db,
        action="TWO_FACTOR_DISABLED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"self_service": True},
    )
    db.commit()
    return {"success": True, "enabled": False}


@router.post("/recovery-codes")
def regenerate_recovery_codes(payload: PasswordRequest, user: CurrentUser, db: DbSession):
    """Replace the recovery codes. The previous ones stop working immediately."""
    rate_limit_check("auth_2fa_recovery_codes", client_key(user_id=user.id))
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is incorrect")
    credential = credential_for(db, user.id)
    if credential is None or not credential.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Two-factor authentication is not enabled")

    codes = _issue_recovery_codes(credential)
    record_audit(
        db,
        action="TWO_FACTOR_RECOVERY_CODES_REGENERATED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"count": len(codes)},
    )
    db.commit()
    return {"success": True, "recovery_codes": codes}


@router.post("/admin-reset/{user_id}")
def admin_reset(user_id: str, user: AdminUser, db: DbSession):
    """Clear somebody else's second factor when they have lost their device.

    Without this an account that loses both its authenticator and its recovery
    codes is unrecoverable. Self-reset is refused: an administrator who can
    still sign in should use `/disable`, which proves possession of a factor.
    Every session of the target is revoked, because the account's security
    posture just changed.
    """
    rate_limit_check("auth_2fa_admin_reset", client_key(user_id=user.id))
    if user_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use the disable endpoint for your own account",
        )
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    credential = credential_for(db, user_id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This user has no two-factor credential")

    now = _now()
    revoked = 0
    for session in db.scalars(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    ).all():
        session.revoked_at = now
        revoked += 1
    db.delete(credential)
    record_audit(
        db,
        action="TWO_FACTOR_RESET_BY_ADMIN",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user_id,
        details={"sessions_revoked": revoked},
    )
    db.commit()
    return {"success": True, "user_id": user_id, "sessions_revoked": revoked}


__all__ = [
    "CHALLENGE_TTL_SECONDS",
    "RECOVERY_CODE_COUNT",
    "confirm_setup",
    "create_challenge",
    "credential_for",
    "decode_challenge",
    "normalise_recovery_code",
    "second_factor_required",
    "verify_second_factor",
]
