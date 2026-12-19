"""Encrypting small secrets at rest.

A TOTP secret is a credential: anyone holding it can generate valid second
factors forever. Storing it in plaintext would mean a database leak is a
complete 2FA bypass, so it is encrypted with Fernet (AES-128-CBC + HMAC) before
it is written.

The key is derived from `SECRET_KEY` with SHA-256. That keeps deployment simple
— no second secret to manage — but it means **rotating `SECRET_KEY` makes every
stored 2FA secret unreadable**. A rotation runbook has to disable 2FA first.
TODO(M9): move this to a dedicated key so `SECRET_KEY` can rotate freely.
"""

import base64
from hashlib import sha256

from cryptography.fernet import Fernet, InvalidToken

from backend.app.core.config import get_settings


class DecryptionError(RuntimeError):
    """Raised when a stored ciphertext cannot be read with the current key."""


def _fernet() -> Fernet:
    # Fernet wants 32 url-safe-base64-encoded bytes; SHA-256 gives exactly 32.
    key = base64.urlsafe_b64encode(sha256(get_settings().secret_key.encode("utf-8")).digest())
    return Fernet(key)


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise DecryptionError(
            "The stored secret could not be decrypted with the current SECRET_KEY. "
            "If the key was rotated, two-factor authentication must be reset."
        ) from exc


__all__ = ["DecryptionError", "decrypt", "encrypt"]
