"""In-process fixed-window rate limiting.

This is a single-process limiter: it protects one Uvicorn worker and is lost on
restart. It is a baseline, not a distributed limiter. A Redis-backed limiter is
tracked in M9 so that multi-worker deployments are actually protected.

Each limit is keyed by ``(bucket, client)`` where the client is the authenticated
user id when available and the client IP otherwise.
"""

import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

# bucket -> (max requests, window seconds)
LIMITS: dict[str, tuple[int, int]] = {
    "auth_login": (10, 300),
    "auth_register": (5, 300),
    "auth_refresh": (30, 300),
    "auth_forgot_password": (5, 900),
    "auth_reset_password": (5, 900),
    # A challenge token proves only that the password step passed, so the second
    # factor gets its own bucket: six digits is a small space and a five-minute
    # challenge would otherwise leave room to brute-force it.
    "auth_2fa_login": (10, 300),
    "auth_2fa_setup": (5, 900),
    "auth_2fa_verify": (10, 300),
    "auth_2fa_disable": (5, 900),
    "auth_2fa_recovery_codes": (3, 900),
    "auth_2fa_admin_reset": (10, 900),
    # Verification codes are six digits, so both the sends and the guesses are
    # limited per account, not only per IP.
    "verification_send": (5, 900),
    "verification_confirm": (10, 900),
    # Irreversible, so the limit is deliberately tight.
    "account_delete": (3, 900),
    "account_export": (10, 900),
    "session_revoke": (30, 300),
    "session_revoke_all": (5, 900),
    "skin_scan": (20, 300),
    # A separate bucket from `skin_scan`: a skin-type classification is a
    # different capability with a different cost, and sharing one bucket would
    # mean a user who has used their scan allowance is refused a skin-type
    # question for a reason that has nothing to do with it (and vice versa).
    "skin_type_classify": (20, 300),
    # The third photo capability, and it gets its own bucket for the same reason
    # the other two did: a user who has used their scan allowance should not be
    # refused a concern check for a reason that has nothing to do with it. It is
    # also the only one of the three that can run a multi-label head, which is a
    # different cost from a single-label one.
    "skin_concerns_detect": (20, 300),
    # The fourth photo capability, and it gets its own bucket for the reason the
    # other three did: a user who has used their scan allowance must not be
    # refused a lighting measurement for a reason that has nothing to do with it.
    # It is also the only one of the four that runs no model at all — two
    # statistics over the pixels — so it is the cheapest of them to serve.
    "skin_lighting_estimate": (20, 300),
    # A suitability question reads the catalog and runs six rules over the
    # ingredients. It gets its own bucket for the reason every other capability
    # did: a user who has used their scan allowance must not be refused a
    # product question for a reason that has nothing to do with it. It is also
    # the cheapest of them — no image, no model, no decode.
    "product_suitability": (60, 300),
    # A recommendation request reads the whole catalog and runs the suitability
    # rules over every product, so it costs more than a single-product question
    # and gets a tighter bucket. It is still a cheap, image-free request, so the
    # limit is generous enough that a person browsing is never throttled.
    "product_recommendations": (30, 300),
    # Every agent turn can run up to six database reads and, when a model is
    # enabled, one completion. Tighter than a scan, looser than an auth bucket:
    # a user asking real questions should not be throttled, and a script driving
    # the endpoint should be.
    "agent_ask": (20, 300),
    "scanner_inspect": (20, 300),
    "community_post": (10, 300),
    "community_comment": (30, 300),
}

_hits: dict[tuple[str, str], list[float]] = defaultdict(list)
_lock = threading.Lock()


def client_key(request: Request | None = None, user_id: str | None = None) -> str:
    if user_id:
        return f"user:{user_id}"
    if request is None:
        return "ip:unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


def _prune(timestamps: list[float], window: int, now: float) -> list[float]:
    cutoff = now - window
    return [stamp for stamp in timestamps if stamp > cutoff]


def check(bucket: str, key: str) -> None:
    """Record a hit and raise 429 when the bucket limit is exceeded."""
    limit, window = LIMITS.get(bucket, (60, 60))
    now = time.monotonic()
    with _lock:
        timestamps = _prune(_hits[(bucket, key)], window, now)
        if len(timestamps) >= limit:
            retry_after = max(1, int(window - (now - timestamps[0])))
            _hits[(bucket, key)] = timestamps
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )
        timestamps.append(now)
        _hits[(bucket, key)] = timestamps


def reset() -> None:
    """Clear all counters. Used by tests."""
    with _lock:
        _hits.clear()
