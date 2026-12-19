"""Email and phone verification, behind the messaging adapters.

`docs/SECURITY.md` and the roadmap both promise verification for new accounts,
and until now there was no endpoint that did any of it. This module is that
implementation.

**Mock-only.** Delivery goes through `core/messaging.py`, whose default senders
print to the console in development and refuse to emit anywhere else. No network
call is made by anything shipped today, so this feature is reported as
Mock-only, never as Done.

Design:

* **Only the hash of a code is stored.** A leaked table of plaintext six-digit
  codes would be directly usable, and these are the codes that prove an address
  or a number belongs to somebody.
* **A code is single use and short-lived** (15 minutes), and a new code for the
  same channel replaces the old one, so "resend" cannot leave a guessable code
  lying around.
* **Wrong guesses are counted per code.** Six digits is a million possibilities;
  the rate limiter alone would still permit a few hundred tries per window.
* **Verification is never a login gate.** Turning it on must not lock out the
  accounts that already exist, so an unverified account keeps working exactly as
  before and verification is recorded as a fact, not enforced as a wall.
* **A phone number is normalised to E.164**, because Bangladeshi numbers are
  typed as `01712345678`, `+8801712345678` and `8801712345678` interchangeably
  and comparing raw strings would treat one person as three.
"""

import hmac
import logging
import re
from datetime import datetime, timedelta, timezone
from secrets import randbelow

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.audit import record as record_audit
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.auth import hash_refresh_token
from backend.app.core.messaging import get_email_sender, get_sms_sender
from backend.app.db.models import User, VerificationCode

router = APIRouter(prefix="/api/v1/verification", tags=["verification"])

logger = logging.getLogger("skinsense.verification")

CODE_LENGTH = 6
CODE_TTL_MINUTES = 15
MAX_ATTEMPTS = 5

CHANNEL_EMAIL = "EMAIL"
CHANNEL_PHONE = "PHONE"
CHANNELS = (CHANNEL_EMAIL, CHANNEL_PHONE)

# Why a code was refused. Deliberately one message for "wrong", "expired" and
# "too many attempts": distinguishing them would confirm that a destination is
# registered and that a code was issued.
INVALID_CODE = "That code is not valid or has expired"

# Bangladesh country code. Local numbers are written with a leading 0.
BD_COUNTRY_CODE = "+880"
_LOCAL_PREFIX = re.compile(r"^0")
_NON_DIGITS = re.compile(r"\D")


def _now() -> datetime:
    """UTC as a naive datetime, to match the `DateTime` columns on SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalise_phone(raw: str) -> str:
    """Return a phone number in E.164, or raise 422.

    Only the Bangladeshi format is accepted today. Accepting arbitrary
    international numbers without a country selector would mean guessing, and a
    wrong guess sends somebody else's code to a stranger.
    """
    cleaned = _NON_DIGITS.sub("", raw or "")
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter a phone number")
    if cleaned.startswith("880"):
        national = cleaned[3:]
    elif cleaned.startswith("0"):
        national = _LOCAL_PREFIX.sub("", cleaned, count=1)
    else:
        national = cleaned
    # Bangladeshi mobile and landline numbers are 10 digits after the country code.
    if not 10 <= len(national) <= 11 or not national.startswith("1"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a Bangladeshi number, for example 01712345678",
        )
    return f"{BD_COUNTRY_CODE}{national}"


def _new_code() -> str:
    """A cryptographically random six-digit code, zero-padded."""
    return str(randbelow(10**CODE_LENGTH)).zfill(CODE_LENGTH)


def _hash(code: str) -> str:
    return hash_refresh_token(code)


def _state(user: User) -> dict:
    return {
        "email": user.email,
        "email_verified": user.email_verified_at is not None,
        "email_verified_at": user.email_verified_at.isoformat() if user.email_verified_at else None,
        "phone": user.phone,
        "phone_verified": user.phone_verified_at is not None,
        "phone_verified_at": user.phone_verified_at.isoformat() if user.phone_verified_at else None,
    }


# --- request bodies -------------------------------------------------------------


class SendEmailRequest(BaseModel):
    pass


class SendPhoneRequest(BaseModel):
    phone: str = Field(min_length=4, max_length=32)


class ConfirmRequest(BaseModel):
    channel: str = Field(min_length=3, max_length=10)
    code: str = Field(min_length=1, max_length=16)


# --- routes ---------------------------------------------------------------------


@router.get("/status")
def verification_status(user: CurrentUser):
    return _state(user)


@router.post("/email/send")
def send_email_code(request: Request, user: CurrentUser, db: DbSession):
    """Issue a code for the account's own email address.

    No address is taken from the request on purpose: the only address a user can
    verify is the one already on the account. Letting a caller supply one would
    make this a way to prove control of somebody else's address.
    """
    rate_limit_check("verification_send", client_key(user_id=user.id))
    if user.email_verified_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email address is already verified")

    code = _new_code()
    _replace_code(db, user.id, CHANNEL_EMAIL, user.email, code)
    db.commit()
    get_email_sender().send(
        user.email,
        "Your SkinSense AI verification code",
        f"Your verification code is {code}. It expires in {CODE_TTL_MINUTES} minutes.\n"
        "If you did not ask for this, you can ignore this message.",
    )
    return {"success": True, "channel": CHANNEL_EMAIL, "expires_in_minutes": CODE_TTL_MINUTES}


@router.post("/phone/send")
def send_phone_code(payload: SendPhoneRequest, request: Request, user: CurrentUser, db: DbSession):
    """Set or change the account's phone number and issue a code for it."""
    rate_limit_check("verification_send", client_key(user_id=user.id))
    phone = normalise_phone(payload.phone)
    if user.phone_verified_at is not None and user.phone == phone:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This phone number is already verified")
    taken = db.scalar(select(User).where(User.phone == phone, User.id != user.id))
    if taken is not None:
        # Generic on purpose: this must not confirm that a number is registered.
        logger.info("verification requested for a phone number already on another account")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That phone number cannot be used with this account",
        )

    user.phone = phone
    user.phone_verified_at = None
    code = _new_code()
    _replace_code(db, user.id, CHANNEL_PHONE, phone, code)
    db.commit()
    get_sms_sender().send(phone, f"SkinSense AI verification code: {code}. Expires in {CODE_TTL_MINUTES} minutes.")
    return {"success": True, "channel": CHANNEL_PHONE, "phone": phone, "expires_in_minutes": CODE_TTL_MINUTES}


@router.post("/confirm")
def confirm(payload: ConfirmRequest, request: Request, user: CurrentUser, db: DbSession):
    """Redeem a code and record the channel as verified."""
    rate_limit_check("verification_confirm", client_key(user_id=user.id))
    channel = payload.channel.strip().upper()
    if channel not in CHANNELS:
        # 422 rather than 404: `channel` is a value in the body, not a path
        # segment, so an unknown one is an unprocessable body rather than a
        # missing resource. The field's length cap answers 422 as well, so a
        # client gets one answer for "I do not know this channel" however it was
        # spelled.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown verification channel"
        )

    destination = user.email if channel == CHANNEL_EMAIL else user.phone
    if not destination:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nothing to verify on this channel")

    record = db.scalar(
        select(VerificationCode).where(
            VerificationCode.user_id == user.id,
            VerificationCode.channel == channel,
            VerificationCode.destination == destination,
            VerificationCode.consumed_at.is_(None),
        )
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CODE)

    now = _now()
    if record.expires_at < now or record.attempts >= MAX_ATTEMPTS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CODE)

    if not hmac.compare_digest(record.code_hash, _hash(payload.code.strip())):
        record.attempts += 1
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CODE)

    record.consumed_at = now
    if channel == CHANNEL_EMAIL:
        user.email_verified_at = now
    else:
        user.phone_verified_at = now
    record_audit(
        db,
        action="CONTACT_VERIFIED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"channel": channel},
    )
    db.commit()
    return {"success": True, **_state(user)}


def _replace_code(db, user_id: str, channel: str, destination: str, code: str) -> None:
    """Store a fresh code for this channel, invalidating any earlier one."""
    for existing in db.scalars(
        select(VerificationCode).where(
            VerificationCode.user_id == user_id,
            VerificationCode.channel == channel,
            VerificationCode.destination == destination,
            VerificationCode.consumed_at.is_(None),
        )
    ).all():
        db.delete(existing)
    # Flush the deletes before adding the replacement. Without this the INSERT is
    # emitted ahead of the DELETE inside one unit of work, and the unique
    # constraint on (user_id, channel, destination) rejects a resend that is
    # logically a replacement. The old row is removed rather than marked consumed,
    # so a superseded code leaves nothing behind to guess.
    db.flush()
    db.add(
        VerificationCode(
            user_id=user_id,
            channel=channel,
            destination=destination,
            code_hash=_hash(code),
            expires_at=_now() + timedelta(minutes=CODE_TTL_MINUTES),
        )
    )


__all__ = [
    "CHANNELS",
    "CHANNEL_EMAIL",
    "CHANNEL_PHONE",
    "CODE_TTL_MINUTES",
    "MAX_ATTEMPTS",
    "confirm",
    "normalise_phone",
    "send_email_code",
    "send_phone_code",
    "verification_status",
]
