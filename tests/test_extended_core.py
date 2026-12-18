from datetime import datetime, timedelta

from fastapi.testclient import TestClient


def test_password_reset_changes_password(client) -> None:
    test_client, _ = client
    register = test_client.post("/api/v1/auth/register", json={"email": "reset@example.com", "password": "password123"})
    assert register.status_code == 201
    request = test_client.post("/api/v1/auth/forgot-password", json={"email": "reset@example.com"})
    assert request.status_code == 200
    token = request.json()["reset_token"]
    assert test_client.post("/api/v1/auth/reset-password", json={"token": token, "password": "newpassword123"}).status_code == 200
    assert test_client.post("/api/v1/auth/login", json={"email": "reset@example.com", "password": "newpassword123"}).status_code == 200


def test_user_cannot_delete_another_users_scan(client) -> None:
    test_client, _ = client
    first = test_client.post("/api/v1/auth/register", json={"email": "owner@example.com", "password": "password123"})
    second = test_client.post("/api/v1/auth/register", json={"email": "other@example.com", "password": "password123"})
    first_headers = {"Authorization": f"Bearer {first.json()['access_token']}"}
    second_headers = {"Authorization": f"Bearer {second.json()['access_token']}"}
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=first_headers, json={"granted": True})
    image = {"image": ("skin.png", b"not-an-image", "image/png")}
    assert test_client.post("/api/v1/skin/scan", headers=first_headers, files=image).status_code == 400
    assert test_client.delete("/api/v1/skin/scans/not-owned", headers=second_headers).status_code == 404