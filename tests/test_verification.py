"""Email and phone verification.

Two properties matter more than the happy path:

1. **A code is never returned by the API.** It reaches the user only through
   the messaging adapter, which in development prints to the console. These
   tests capture it by replacing the sender, never by reading a response.
2. **Verification is not a login gate.** Turning the feature on must not lock
   out the accounts that already exist, so an unverified account keeps signing
   in exactly as before.
"""

import re

import pytest
from sqlalchemy import select

from backend.app.api import verification
from backend.app.core import messaging
from backend.app.db.models import AuditLog, User, VerificationCode

PASSWORD = "password123"


class CapturingEmail:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.messages.append((to, subject, body))

    @property
    def last_code(self) -> str:
        return re.search(r"\b(\d{6})\b", self.messages[-1][2]).group(1)


class CapturingSms:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send(self, to: str, body: str) -> None:
        self.messages.append((to, body))

    @property
    def last_code(self) -> str:
        return re.search(r"\b(\d{6})\b", self.messages[-1][1]).group(1)


@pytest.fixture(autouse=True)
def capturing_senders():
    """Replace both senders, and restore them so no other test sees a stub."""
    email, sms = CapturingEmail(), CapturingSms()
    messaging.set_email_sender(email)
    messaging.set_sms_sender(sms)
    yield email, sms
    messaging.reset_senders()


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _send_email(test_client, headers: dict) -> None:
    assert test_client.post("/api/v1/verification/email/send", headers=headers).status_code == 200


def _send_phone(test_client, headers: dict, phone: str) -> None:
    assert test_client.post(
        "/api/v1/verification/phone/send", headers=headers, json={"phone": phone}
    ).status_code == 200


def _confirm(test_client, headers: dict, channel: str, code: str):
    return test_client.post(
        "/api/v1/verification/confirm", headers=headers, json={"channel": channel, "code": code}
    )


# --- defaults -------------------------------------------------------------------


def test_a_new_account_is_unverified(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "fresh@example.com")
    status = test_client.get("/api/v1/verification/status", headers=headers).json()
    assert status["email_verified"] is False
    assert status["email_verified_at"] is None
    assert status["phone"] is None
    assert status["phone_verified"] is False


def test_an_unverified_account_can_still_sign_in(client) -> None:
    """Verification must not become a wall that locks out existing accounts."""
    test_client, _ = client
    _register(test_client, "unverified@example.com")
    response = test_client.post(
        "/api/v1/auth/login", json={"email": "unverified@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


# --- the code never appears in a response ---------------------------------------


def test_the_code_is_never_in_the_send_response(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "noleak@example.com")
    response = test_client.post("/api/v1/verification/email/send", headers=headers)
    assert response.status_code == 200
    assert email_sender.last_code not in response.text
    assert "code" not in response.json()


def test_the_code_is_never_in_the_status_response(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "noleak2@example.com")
    _send_email(test_client, headers)
    assert email_sender.last_code not in test_client.get(
        "/api/v1/verification/status", headers=headers
    ).text


def test_only_the_hash_of_the_code_is_stored(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "hashed@example.com")
    _send_email(test_client, headers)
    code = email_sender.last_code
    with session_factory() as db:
        stored = db.scalar(select(VerificationCode))
        assert code not in stored.code_hash
        assert len(stored.code_hash) == 64


def test_the_email_goes_to_the_account_address_not_a_supplied_one(client, capturing_senders) -> None:
    """A caller must not be able to prove control of somebody else's address."""
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "mine@example.com")
    test_client.post(
        "/api/v1/verification/email/send",
        headers=headers,
        json={"email": "victim@example.com"},
    )
    assert email_sender.messages[-1][0] == "mine@example.com"


# --- happy path -----------------------------------------------------------------


def test_confirming_the_email_marks_it_verified(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "verify@example.com")
    _send_email(test_client, headers)
    response = _confirm(test_client, headers, "EMAIL", email_sender.last_code)
    assert response.status_code == 200
    assert response.json()["email_verified"] is True
    assert response.json()["email_verified_at"]


def test_verification_survives_a_reload(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "persist@example.com")
    _send_email(test_client, headers)
    _confirm(test_client, headers, "EMAIL", email_sender.last_code)
    assert test_client.get("/api/v1/verification/status", headers=headers).json()["email_verified"] is True


def test_confirming_writes_an_audit_row(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "audited@example.com")
    _send_email(test_client, headers)
    _confirm(test_client, headers, "EMAIL", email_sender.last_code)
    with session_factory() as db:
        actions = {row.action for row in db.scalars(select(AuditLog)).all()}
    assert "CONTACT_VERIFIED" in actions


def test_the_audit_row_never_contains_the_code(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "audited2@example.com")
    _send_email(test_client, headers)
    code = email_sender.last_code
    _confirm(test_client, headers, "EMAIL", code)
    with session_factory() as db:
        blob = " ".join(str(row.details) for row in db.scalars(select(AuditLog)).all())
    assert code not in blob


# --- single use, expiry, replacement --------------------------------------------


def test_a_code_is_single_use(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "once@example.com")
    _send_email(test_client, headers)
    code = email_sender.last_code
    assert _confirm(test_client, headers, "EMAIL", code).status_code == 200
    assert _confirm(test_client, headers, "EMAIL", code).status_code == 401


def test_an_expired_code_is_refused(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "expired@example.com")
    _send_email(test_client, headers)
    code = email_sender.last_code
    with session_factory() as db:
        record = db.scalar(select(VerificationCode))
        record.expires_at = verification._now() - __import__("datetime").timedelta(minutes=1)
        db.commit()
    assert _confirm(test_client, headers, "EMAIL", code).status_code == 401


def test_resending_replaces_the_old_code(client, capturing_senders) -> None:
    """A code that was never delivered must not stay guessable."""
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "resend@example.com")
    _send_email(test_client, headers)
    first = email_sender.last_code
    _send_email(test_client, headers)
    second = email_sender.last_code

    with session_factory() as db:
        assert db.query(VerificationCode).count() == 1
    assert _confirm(test_client, headers, "EMAIL", first).status_code == 401
    assert _confirm(test_client, headers, "EMAIL", second).status_code == 200


def test_a_wrong_code_is_refused(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "wrong@example.com")
    _send_email(test_client, headers)
    assert _confirm(test_client, headers, "EMAIL", "000000").status_code == 401


def test_wrong_guesses_are_counted_and_then_refused(client, capturing_senders) -> None:
    """Six digits is a million possibilities; the limiter alone is not enough."""
    email_sender, _ = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "brute@example.com")
    _send_email(test_client, headers)
    code = email_sender.last_code

    for _ in range(verification.MAX_ATTEMPTS):
        assert _confirm(test_client, headers, "EMAIL", "000000").status_code == 401
    # The real code is now refused too, because the code is burned.
    assert _confirm(test_client, headers, "EMAIL", code).status_code == 401
    with session_factory() as db:
        assert db.scalar(select(VerificationCode)).attempts >= verification.MAX_ATTEMPTS


def test_confirming_without_a_code_is_a_401(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "nocode@example.com")
    assert _confirm(test_client, headers, "EMAIL", "123456").status_code == 401


@pytest.mark.parametrize("typed", ["CARRIER", "CARRIER_PIGEON", "sms"])
def test_an_unknown_channel_is_refused(client, typed: str) -> None:
    """`CARRIER` is short enough to reach the route's own channel check, while
    `CARRIER_PIGEON` is stopped by the field's length cap. Both must answer 422,
    or a client would see two different answers to the same question depending on
    how the channel happened to be spelled. `sms` is the near miss: it is a real
    word for the thing, so accepting it would mean the channel set had drifted."""
    test_client, _ = client
    headers = _register(test_client, f"channel{abs(hash(typed))}@example.com")
    assert _confirm(test_client, headers, typed, "123456").status_code == 422


def test_the_channel_is_normalised_before_it_is_matched(client, capturing_senders) -> None:
    """`  email  ` must reach the same code as `EMAIL`. If the strip/upper ran
    after the membership check, a lower-case or padded channel would be refused
    as unknown even though the client meant a real one."""
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "normalised@example.com")
    _send_email(test_client, headers)
    assert _confirm(test_client, headers, "  email  ", email_sender.last_code).status_code == 200


def test_sending_to_an_already_verified_email_is_a_conflict(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "twice@example.com")
    _send_email(test_client, headers)
    _confirm(test_client, headers, "EMAIL", email_sender.last_code)
    assert test_client.post("/api/v1/verification/email/send", headers=headers).status_code == 409


# --- phone ----------------------------------------------------------------------


def test_a_phone_number_is_stored_in_e164(client, capturing_senders) -> None:
    _, sms_sender = capturing_senders
    test_client, session_factory = client
    headers = _register(test_client, "phone@example.com")
    _send_phone(test_client, headers, "01712345678")
    with session_factory() as db:
        assert db.scalar(select(User).where(User.email == "phone@example.com")).phone == "+8801712345678"
    assert sms_sender.messages[-1][0] == "+8801712345678"


@pytest.mark.parametrize(
    "typed",
    ["01712345678", "+8801712345678", "8801712345678", "017 1234 5678", "017-1234-5678"],
)
def test_the_same_number_typed_differently_is_one_number(client, capturing_senders, typed: str) -> None:
    _, sms_sender = capturing_senders
    test_client, _ = client
    headers = _register(test_client, f"format{abs(hash(typed))}@example.com")
    _send_phone(test_client, headers, typed)
    assert sms_sender.messages[-1][0] == "+8801712345678"


@pytest.mark.parametrize("typed", ["", "12345", "abcdefghij", "0171234", "+441234567890"])
def test_a_number_that_is_not_bangladeshi_is_refused(client, typed: str) -> None:
    test_client, _ = client
    headers = _register(test_client, f"bad{abs(hash(typed))}@example.com")
    response = test_client.post("/api/v1/verification/phone/send", headers=headers, json={"phone": typed})
    assert response.status_code in (401, 422)


def test_confirming_the_phone_marks_it_verified(client, capturing_senders) -> None:
    _, sms_sender = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "phone2@example.com")
    _send_phone(test_client, headers, "01712345678")
    response = _confirm(test_client, headers, "PHONE", sms_sender.last_code)
    assert response.status_code == 200
    assert response.json()["phone_verified"] is True
    assert response.json()["phone"] == "+8801712345678"


def test_a_phone_already_on_another_account_is_refused(client) -> None:
    """Otherwise one number could verify any number of accounts."""
    test_client, _ = client
    first = _register(test_client, "owner@example.com")
    second = _register(test_client, "thief@example.com")
    _send_phone(test_client, first, "01712345678")
    response = test_client.post(
        "/api/v1/verification/phone/send", headers=second, json={"phone": "01712345678"}
    )
    assert response.status_code == 409


def test_changing_a_phone_clears_the_old_verification(client, capturing_senders) -> None:
    _, sms_sender = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "change@example.com")
    _send_phone(test_client, headers, "01712345678")
    _confirm(test_client, headers, "PHONE", sms_sender.last_code)

    _send_phone(test_client, headers, "01812345678")
    status = test_client.get("/api/v1/verification/status", headers=headers).json()
    assert status["phone"] == "+8801812345678"
    assert status["phone_verified"] is False


def test_confirming_a_phone_when_none_is_set_is_a_404(client) -> None:
    test_client, _ = client
    headers = _register(test_client, "nophone@example.com")
    assert _confirm(test_client, headers, "PHONE", "123456").status_code == 404


def test_an_email_code_cannot_verify_a_phone(client, capturing_senders) -> None:
    """Channels must not be interchangeable."""
    email_sender, _ = capturing_senders
    test_client, _ = client
    headers = _register(test_client, "crosschannel@example.com")
    _send_email(test_client, headers)
    _send_phone(test_client, headers, "01712345678")
    assert _confirm(test_client, headers, "PHONE", email_sender.last_code).status_code == 401


# --- isolation ------------------------------------------------------------------


def test_one_user_cannot_confirm_another_users_code(client, capturing_senders) -> None:
    email_sender, _ = capturing_senders
    test_client, _ = client
    victim = _register(test_client, "victim@example.com")
    attacker = _register(test_client, "attacker@example.com")
    _send_email(test_client, victim)
    # The attacker sends their own code first, then tries the victim's.
    _send_email(test_client, attacker)
    assert _confirm(test_client, attacker, "EMAIL", email_sender.messages[0][2][-6:]).status_code == 401


def test_the_verification_routes_require_authentication(client) -> None:
    test_client, _ = client
    assert test_client.get("/api/v1/verification/status").status_code == 401
    assert test_client.post("/api/v1/verification/email/send").status_code == 401
    assert test_client.post("/api/v1/verification/phone/send", json={"phone": "01712345678"}).status_code == 401
    assert test_client.post(
        "/api/v1/verification/confirm", json={"channel": "EMAIL", "code": "123456"}
    ).status_code == 401


def test_sending_is_rate_limited(client) -> None:
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _register(test_client, "limited@example.com")
    limit, _ = ratelimit.LIMITS["verification_send"]
    statuses = [
        test_client.post("/api/v1/verification/email/send", headers=headers).status_code
        for _ in range(limit + 1)
    ]
    assert statuses[-1] == 429


# --- senders --------------------------------------------------------------------


def test_the_console_email_sender_refuses_to_emit_outside_development(monkeypatch, capsys) -> None:
    from backend.app.core import config

    monkeypatch.setattr(config.get_settings(), "app_env", "production")
    messaging.ConsoleEmailSender().send("person@example.com", "subject", "code 123456")
    captured = capsys.readouterr()
    assert "123456" not in captured.out
    assert "123456" not in captured.err


def test_the_console_sms_sender_refuses_to_emit_outside_development(monkeypatch, capsys) -> None:
    from backend.app.core import config

    monkeypatch.setattr(config.get_settings(), "app_env", "production")
    messaging.ConsoleSmsSender().send("+8801712345678", "code 123456")
    captured = capsys.readouterr()
    assert "123456" not in captured.out
    assert "123456" not in captured.err


def test_the_console_senders_do_emit_in_development(capsys) -> None:
    messaging.ConsoleEmailSender().send("person@example.com", "subject", "code 123456")
    messaging.ConsoleSmsSender().send("+8801712345678", "code 654321")
    captured = capsys.readouterr()
    assert "123456" in captured.out
    assert "654321" in captured.out
