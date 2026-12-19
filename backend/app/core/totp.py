"""RFC 6238 TOTP, implemented on the standard library.

`pyotp` is not installed and a second dependency for 60 lines of well-specified
arithmetic is not worth it. The algorithm is fixed by RFC 6238 (TOTP) on top of
RFC 4226 (HOTP), so there is nothing to invent — only to get right, which is why
`tests/test_totp.py` checks the output against the RFC's own test vectors rather
than against this implementation.

Default: 6 digits, 30-second step, SHA-1. That is what every authenticator app
assumes, so the defaults are not configurable at the user level on purpose.
"""

import base64
import hmac
import struct
import time
from hashlib import sha1


DIGITS = 6
PERIOD = 30
# ±1 step covers clock drift between the server and the phone. Wider windows
# measurably increase the value of a stolen code, so this stays at 1.
DEFAULT_WINDOW = 1


def generate_secret() -> str:
    """A fresh base32 secret. 160 bits, the size RFC 4226 recommends."""
    from secrets import token_bytes

    return base64.b32encode(token_bytes(20)).decode("ascii").rstrip("=")


def normalise_secret(secret: str) -> str:
    """Uppercase, strip spaces and padding, so a pasted secret still works."""
    return secret.upper().replace(" ", "").replace("-", "").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    normalised = normalise_secret(secret)
    padding = "=" * (-len(normalised) % 8)
    try:
        return base64.b32decode(normalised + padding, casefold=True)
    except Exception as exc:
        raise ValueError("The secret is not valid base32") from exc


def code_at(secret: str, counter: int, digits: int = DIGITS) -> str:
    """The HOTP value for a counter (RFC 4226)."""
    key = _decode_secret(secret)
    digest = hmac.new(key, struct.pack(">Q", counter), sha1).digest()
    # Dynamic truncation: the low nibble of the last byte picks the 4-byte window.
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10**digits)).zfill(digits)


def code_now(secret: str, at: float | None = None, digits: int = DIGITS) -> str:
    """The TOTP value for the current 30-second step."""
    timestamp = time.time() if at is None else at
    return code_at(secret, int(timestamp // PERIOD), digits)


def matched_step(secret: str, code: str, at: float | None = None, window: int = DEFAULT_WINDOW) -> int | None:
    """The time step `code` matches within ±`window` steps, or None.

    Every step in the window is compared with no early exit, so the work is
    constant regardless of which step matches. A 6-digit code is small enough
    that a timing oracle is worth closing, even though the rate limiter is the
    real defence.

    Returning the step rather than a bool lets a caller use it as a replay
    guard: a code stays valid for its whole 30-second step, so without recording
    which step was consumed, a code seen in transit could be reused.
    """
    candidate = (code or "").strip().replace(" ", "")
    if not candidate.isdigit() or len(candidate) != DIGITS:
        return None
    timestamp = time.time() if at is None else at
    counter = int(timestamp // PERIOD)
    matched: int | None = None
    for offset in range(-window, window + 1):
        step = counter + offset
        if hmac.compare_digest(code_at(secret, step), candidate):
            # Keep the highest match: it is the most conservative value for a
            # replay guard, because it refuses the largest set of later steps.
            matched = step if matched is None else max(matched, step)
    return matched


def verify(secret: str, code: str, at: float | None = None, window: int = DEFAULT_WINDOW) -> bool:
    """True when `code` is valid for this secret within ±`window` steps."""
    return matched_step(secret, code, at, window) is not None


def provisioning_uri(secret: str, account: str, issuer: str = "SkinSense AI") -> str:
    """An `otpauth://` URI for the QR code in an authenticator app."""
    from urllib.parse import quote

    return (
        f"otpauth://totp/{quote(issuer)}:{quote(account)}"
        f"?secret={normalise_secret(secret)}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"
    )


__all__ = [
    "DEFAULT_WINDOW",
    "DIGITS",
    "PERIOD",
    "code_at",
    "code_now",
    "generate_secret",
    "matched_step",
    "normalise_secret",
    "provisioning_uri",
    "verify",
]
