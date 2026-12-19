"""Session and device management.

A user needs to see which devices are signed in to their account and be able to
end one they do not recognise. Until now a refresh token could be revoked, but
there was no way to list sessions and — more importantly — revoking one did not
actually stop the access token it had already issued. The access token stayed
valid until it expired, so "sign out this device" was a promise, not a mechanism.

Access tokens now carry the session id (`sid`) they were minted for, and
`get_current_user` requires that session to still be live. Revoking a session
therefore takes effect on the very next request.

The device fields are display-only. `ip_address` is read from `X-Forwarded-For`,
which a client controls, so it is never used for an access decision — only to
help a user recognise a session. Nothing here is a device fingerprint.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select

from backend.app.api.audit import record as record_audit
from backend.app.api.cookies import clear_auth_cookies
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.db.models import UserSession

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

# How many sessions one account may hold open at once. Overflowing ones are
# revoked rather than refused, so signing in on a new phone does not lock the
# user out of the phone they are holding.
MAX_ACTIVE_SESSIONS = 10


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _live_sessions(db, user_id: str) -> list[UserSession]:
    """Live sessions, newest first.

    Ordered by `last_used_at` falling back to `created_at`, then by `id`.
    `created_at` comes from `CURRENT_TIMESTAMP`, which has **one-second**
    resolution in SQLite, so two sessions created in the same second would
    otherwise come back in an arbitrary order — and the cap below would evict an
    arbitrary one rather than the oldest. `last_used_at` is written from Python
    with microsecond precision, so it breaks those ties for real. The `id`
    tiebreak keeps the order deterministic for rows that predate it.
    """
    recency = func.coalesce(UserSession.last_used_at, UserSession.created_at)
    return list(
        db.scalars(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .order_by(recency.desc(), UserSession.id.desc())
        ).all()
    )


def _payload(session: UserSession, current_session_id: str | None) -> dict:
    return {
        "id": session.id,
        "user_agent": session.user_agent,
        "ip_address": session.ip_address,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "last_used_at": session.last_used_at.isoformat() if session.last_used_at else None,
        "expires_at": session.expires_at.isoformat() if session.expires_at else None,
        "current": session.id == current_session_id,
    }


def enforce_session_cap(db, user_id: str) -> int:
    """Revoke the oldest sessions beyond the cap. Returns how many were revoked."""
    overflow = _live_sessions(db, user_id)[MAX_ACTIVE_SESSIONS:]
    now = _now()
    for session in overflow:
        session.revoked_at = now
    return len(overflow)


@router.get("")
def list_sessions(request: Request, user: CurrentUser, db: DbSession):
    """Every live session for the caller, newest first, with the current one marked."""
    current_session_id = getattr(request.state, "session_id", None)
    sessions = _live_sessions(db, user.id)
    return {
        "sessions": [_payload(session, current_session_id) for session in sessions],
        "max_active_sessions": MAX_ACTIVE_SESSIONS,
    }


@router.delete("/{session_id}")
def revoke_session(session_id: str, user: CurrentUser, db: DbSession):
    """Revoke one of the caller's own sessions.

    Scoped to `user_id` on purpose: a session id belonging to somebody else must
    be indistinguishable from one that does not exist, otherwise this endpoint
    would confirm the existence of other users' sessions.
    """
    rate_limit_check("session_revoke", client_key(user_id=user.id))
    session = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    session.revoked_at = _now()
    record_audit(
        db,
        action="SESSION_REVOKED",
        actor_user_id=user.id,
        entity_type="user_session",
        entity_id=session.id,
        details={"self_service": True},
    )
    db.commit()
    return {"success": True, "revoked_session_id": session.id}


@router.delete("")
def revoke_all_sessions(
    request: Request,
    response: Response,
    user: CurrentUser,
    db: DbSession,
    keep_current: bool = False,
):
    """Revoke every live session, optionally keeping the one making the request.

    `keep_current=false` is "sign out everywhere": the caller's own access token
    dies too, which is the point.

    The cookies are cleared **by the server**, not by the client. Revoking the
    session rows is what stops the tokens working, but the browser would still be
    holding them: the access cookie is `httpOnly`, so JavaScript cannot delete
    it, and a page that merely redirected to `/login` would leave a token for a
    session the server no longer honours sitting in the jar — where it keeps
    being sent on every request until its 30 minutes are up, and a shared device
    keeps it for the next person. The only actor that can remove an httpOnly
    cookie is the server that set it, so the deletion headers go out with the
    revocation.

    The cookies are cleared only when the caller signed out *everywhere*. With
    `keep_current=true` the caller's own session survives by design, so clearing
    its cookies would sign them out of the device they deliberately kept.
    """
    rate_limit_check("session_revoke_all", client_key(user_id=user.id))
    current_session_id = getattr(request.state, "session_id", None)
    now = _now()
    revoked = 0
    for session in _live_sessions(db, user.id):
        if keep_current and session.id == current_session_id:
            continue
        session.revoked_at = now
        revoked += 1
    record_audit(
        db,
        action="SESSIONS_REVOKED",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        details={"revoked": revoked, "kept_current": keep_current},
    )
    db.commit()
    if not keep_current:
        clear_auth_cookies(response)
    return {"success": True, "revoked": revoked, "kept_current": keep_current}


__all__ = [
    "MAX_ACTIVE_SESSIONS",
    "enforce_session_cap",
    "list_sessions",
    "revoke_all_sessions",
    "revoke_session",
]
