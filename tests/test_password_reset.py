"""Password reset must not leak the token and must revoke sessions."""

from fastapi.testclient import TestClient

from backend.app.api import password_reset


class CapturingSender:
    def __init__(self):
        self.tokens: list[str] = []

    def send(self, email: str, token: str) -> None:
        self.tokens.append(token)


def _register(test_client: TestClient, email: str) -> dict:
    response = test_client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    assert response.status_code == 201
    return response.json()


def test_forgot_password_does_not_return_the_token(client):
    test_client, _ = client
    sender = CapturingSender()
    password_reset.set_reset_sender(sender)
    _register(test_client, "reset@example.com")

    response = test_client.post("/api/v1/auth/forgot-password", json={"email": "reset@example.com"})
    assert response.status_code == 200
    body = response.json()
    assert "reset_token" not in body
    assert "token" not in body
    assert body == {"success": True, "message": password_reset.GENERIC_MESSAGE}
    # The token exists, but only the sender ever sees it.
    assert len(sender.tokens) == 1


def test_unknown_email_is_indistinguishable(client):
    test_client, _ = client
    known = test_client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == 200
    assert known.json() == {"success": True, "message": password_reset.GENERIC_MESSAGE}


def test_reset_changes_password_and_revokes_sessions(client):
    test_client, _ = client
    sender = CapturingSender()
    password_reset.set_reset_sender(sender)
    tokens = _register(test_client, "rotate@example.com")
    old_refresh = tokens["refresh_token"]

    test_client.post("/api/v1/auth/forgot-password", json={"email": "rotate@example.com"})
    token = sender.tokens[-1]

    assert test_client.post(
        "/api/v1/auth/reset-password", json={"token": token, "password": "newpassword123"}
    ).status_code == 200
    assert test_client.post(
        "/api/v1/auth/login", json={"email": "rotate@example.com", "password": "newpassword123"}
    ).status_code == 200
    # The pre-reset refresh token must no longer work.
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401


def test_reset_token_is_single_use(client):
    test_client, _ = client
    sender = CapturingSender()
    password_reset.set_reset_sender(sender)
    _register(test_client, "once@example.com")
    test_client.post("/api/v1/auth/forgot-password", json={"email": "once@example.com"})
    token = sender.tokens[-1]

    assert test_client.post(
        "/api/v1/auth/reset-password", json={"token": token, "password": "newpassword123"}
    ).status_code == 200
    assert test_client.post(
        "/api/v1/auth/reset-password", json={"token": token, "password": "otherpassword123"}
    ).status_code == 400


def test_console_sender_refuses_to_emit_outside_development(monkeypatch, capsys):
    from backend.app.core import config

    monkeypatch.setattr(config.get_settings(), "app_env", "production")
    password_reset.ConsoleResetSender().send("person@example.com", "secret-token")
    captured = capsys.readouterr()
    assert "secret-token" not in captured.out
    assert "secret-token" not in captured.err
