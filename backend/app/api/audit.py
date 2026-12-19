"""Audit logging for sensitive actions.

`AuditLog` already existed and the model registry wrote to it, but nothing else
did: there was no way to answer "who changed this seller's status" or "who
deleted that account". This module is the single write path.

Design constraints:

* **Never raise into the request.** An audit failure must not turn a completed
  action into a 500, so `record` swallows its own errors and logs them.
* **Never store secrets.** Callers pass a `details` dict; `record` drops any key
  whose name looks like a credential. See `_REDACTED_KEYS`.
* **Do not commit.** The caller's transaction owns the commit, so an audit row
  written by a rolled-back action is rolled back with it.
"""

import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.app.db.models import AuditLog

logger = logging.getLogger("skinsense.audit")

# Key names that must never be persisted, matched case-insensitively as substrings.
_REDACTED_KEYS = (
    "password",
    "token",
    "secret",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
)

REDACTED = "[redacted]"


def _scrub(value: Any, key: str = "") -> Any:
    """Return `value` with any credential-shaped key replaced by a marker."""
    if any(marker in key.lower() for marker in _REDACTED_KEYS):
        return REDACTED
    if isinstance(value, dict):
        return {item_key: _scrub(item, item_key) for item_key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    return value


def record(
    db: Session,
    *,
    action: str,
    actor_user_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog | None:
    """Add an audit row to the caller's transaction.

    Returns the row, or None when it could not be written. The caller is
    responsible for `db.commit()`.
    """
    try:
        entry = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=_scrub(details or {}),
        )
        db.add(entry)
        return entry
    except Exception:  # pragma: no cover - defensive; must never break a request
        logger.exception("could not write audit row for action %s", action)
        return None
