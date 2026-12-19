"""Outbound email and SMS, behind an adapter.

Nothing here talks to a provider. The default senders write to the console
**and only in development**; outside development they refuse to emit and log an
error instead, so a misconfigured deployment fails visibly rather than silently
dropping verification codes. A user would then wait for a message that was never
sent, which is the worst possible failure for a code they cannot work around.

Real providers belong in this module, selected by an environment variable, and
are tracked in M8. **No network call is made by anything shipped today**, which
is why every feature that depends on this module is reported as Mock-only.

TODO(M8): add SMTP and SMS provider implementations, selected by env, and fail
closed at startup when `APP_ENV` is not development and no provider is set.
TODO(M8): fold `api/password_reset.py`'s own console sender into this module so
there is one place that decides how a message leaves the system.
"""

import logging
from typing import Protocol

from backend.app.core.config import get_settings

logger = logging.getLogger("skinsense.messaging")


class EmailSender(Protocol):
    """Anything that can deliver a plain-text email."""

    def send(self, to: str, subject: str, body: str) -> None: ...


class SmsSender(Protocol):
    """Anything that can deliver a short text message."""

    def send(self, to: str, body: str) -> None: ...


class ConsoleEmailSender:
    """Development sender. Prints the message, and only in development."""

    def send(self, to: str, subject: str, body: str) -> None:
        if get_settings().app_env != "development":
            logger.error(
                "email to %s was not sent: no sender is configured outside development",
                to,
            )
            return
        print(f"[development only] email to {to} — {subject}\n{body}", flush=True)


class ConsoleSmsSender:
    """Development sender. Prints the message, and only in development."""

    def send(self, to: str, body: str) -> None:
        if get_settings().app_env != "development":
            logger.error(
                "sms to %s was not sent: no sender is configured outside development",
                to,
            )
            return
        print(f"[development only] sms to {to}: {body}", flush=True)


_email_sender: EmailSender = ConsoleEmailSender()
_sms_sender: SmsSender = ConsoleSmsSender()


def set_email_sender(sender: EmailSender) -> None:
    """Override the email sender. Used by tests to capture the message."""
    global _email_sender
    _email_sender = sender


def get_email_sender() -> EmailSender:
    return _email_sender


def set_sms_sender(sender: SmsSender) -> None:
    """Override the SMS sender. Used by tests to capture the message."""
    global _sms_sender
    _sms_sender = sender


def get_sms_sender() -> SmsSender:
    return _sms_sender


def reset_senders() -> None:
    """Restore the development senders. Used by tests."""
    global _email_sender, _sms_sender
    _email_sender = ConsoleEmailSender()
    _sms_sender = ConsoleSmsSender()


__all__ = [
    "ConsoleEmailSender",
    "ConsoleSmsSender",
    "EmailSender",
    "SmsSender",
    "get_email_sender",
    "get_sms_sender",
    "reset_senders",
    "set_email_sender",
    "set_sms_sender",
]
