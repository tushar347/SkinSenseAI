"""M0 foundation: runtime guard, error envelope, request IDs, readiness, uploads, limits.

These cover the pieces that make the API safe to expose, not the product features.
"""

import io
import random

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.api import ratelimit
from backend.app.api.uploads import (
    ALLOWED_CONTENT_TYPES,
    is_within_size_limit,
    normalise_filename,
    safe_storage_key,
    sniff_image,
)
from backend.app.core.config import DEFAULT_SECRET_KEY, MIN_SECRET_KEY_LENGTH, Settings


def _png_bytes(size=(64, 64)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 180, 170)).save(buffer, format="PNG")
    return buffer.getvalue()


def _quality_png_bytes(size=(256, 256)) -> bytes:
    """A textured PNG that passes `assess_image_quality`.

    A flat colour image is rejected as blurry, which would make the scan return
    QUALITY_REJECTED and never reach the image-retention path under test.
    """
    random.seed(0)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (random.randint(60, 200), random.randint(60, 200), random.randint(60, 200))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# --- runtime configuration guard -------------------------------------------------


def test_default_secret_is_refused_outside_development() -> None:
    settings = Settings(app_env="production", secret_key=DEFAULT_SECRET_KEY, dev_mock_ai=False)
    with pytest.raises(RuntimeError) as error:
        settings.validate_runtime()
    assert "SECRET_KEY" in str(error.value)


def test_short_secret_is_refused_outside_development() -> None:
    settings = Settings(app_env="production", secret_key="x" * (MIN_SECRET_KEY_LENGTH - 1), dev_mock_ai=False)
    with pytest.raises(RuntimeError):
        settings.validate_runtime()


def test_mock_ai_is_refused_outside_development() -> None:
    settings = Settings(app_env="production", secret_key="y" * MIN_SECRET_KEY_LENGTH, dev_mock_ai=True)
    with pytest.raises(RuntimeError) as error:
        settings.validate_runtime()
    assert "DEV_MOCK_AI" in str(error.value)


def test_development_may_use_the_shipped_default() -> None:
    Settings(app_env="development", secret_key=DEFAULT_SECRET_KEY, dev_mock_ai=True).validate_runtime()


# --- request IDs and the uniform error envelope ----------------------------------


def test_every_response_carries_a_request_id(client) -> None:
    test_client, _ = client
    response = test_client.get("/health")
    assert response.status_code == 200
    assert response.headers["X-Request-ID"]


def test_client_supplied_request_id_is_echoed(client) -> None:
    test_client, _ = client
    response = test_client.get("/health", headers={"X-Request-ID": "trace-me-123"})
    assert response.headers["X-Request-ID"] == "trace-me-123"


def test_http_errors_use_the_shared_envelope(client) -> None:
    test_client, _ = client
    response = test_client.get("/api/v1/auth/me")
    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_401"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert body["error"]["details"] == {}


def test_validation_errors_use_the_shared_envelope(client) -> None:
    test_client, _ = client
    response = test_client.post("/api/v1/auth/register", json={"email": "not-an-email"})
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]["errors"]


# --- health and readiness --------------------------------------------------------


def test_health_reports_the_resolved_model_source(client) -> None:
    test_client, _ = client
    body = test_client.get("/api/v1/health").json()
    assert body["status"] in ("ok", "degraded")
    # Development runs the mock; it must never be reported as a loaded model.
    assert body["ai"] == "development_mock"


def test_readiness_actually_queries_the_database(client) -> None:
    test_client, _ = client
    body = test_client.get("/api/v1/health/ready").json()
    assert body["database"] == "ok"
    assert body["status"] == "ok"


# --- upload sniffing -------------------------------------------------------------


def test_sniff_identifies_real_png_bytes() -> None:
    sniffed = sniff_image(_png_bytes())
    assert sniffed is not None
    assert sniffed.content_type == "image/png"
    assert sniffed.suffix == ".png"
    assert sniffed.content_type in ALLOWED_CONTENT_TYPES


def test_sniff_rejects_a_non_image_renamed_to_png() -> None:
    assert sniff_image(b"this is definitely not an image") is None


def test_storage_key_ignores_the_client_filename() -> None:
    # A traversal filename and a misleading extension must both be discarded.
    assert safe_storage_key(_png_bytes(), "../../etc/passwd.png") == ".png"
    assert safe_storage_key(b"not an image", "photo.png") == ".bin"


def test_normalise_filename_keeps_only_a_basename() -> None:
    assert normalise_filename("../../etc/passwd") == "passwd"
    assert normalise_filename(None) == ""


def test_size_limit_is_enforced_on_bytes() -> None:
    data = _png_bytes()
    assert is_within_size_limit(data, len(data)) is True
    assert is_within_size_limit(data, len(data) - 1) is False


def test_scan_rejects_a_fake_image_that_declares_a_png_content_type(client) -> None:
    test_client, _ = client
    registered = test_client.post(
        "/api/v1/auth/register", json={"email": "sniff@example.com", "password": "password123"}
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True})
    response = test_client.post(
        "/api/v1/skin/scan",
        headers=headers,
        files={"image": ("skin.png", b"not-an-image", "image/png")},
    )
    assert response.status_code == 400


# --- rate limiting ---------------------------------------------------------------


def test_login_attempts_are_rate_limited(client) -> None:
    test_client, _ = client
    limit, _ = ratelimit.LIMITS["auth_login"]
    # The password must satisfy the schema, otherwise validation rejects the request
    # before the route body runs and the limiter is never reached.
    payload = {"email": "nobody@example.com", "password": "wrongpassword123"}
    statuses = [test_client.post("/api/v1/auth/login", json=payload).status_code for _ in range(limit + 1)]
    assert statuses[-1] == 429
    assert statuses[:-1].count(401) == limit


def test_rate_limited_response_advertises_retry_after(client) -> None:
    test_client, _ = client
    limit, _ = ratelimit.LIMITS["auth_login"]
    payload = {"email": "nobody@example.com", "password": "wrongpassword123"}
    for _ in range(limit):
        test_client.post("/api/v1/auth/login", json=payload)
    blocked = test_client.post("/api/v1/auth/login", json=payload)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_image_history_consent_gates_storage(client, monkeypatch) -> None:
    """A scan may be analysed without image retention, but not stored without consent."""
    from backend.app.core import config

    monkeypatch.setattr(config.get_settings(), "store_scan_images", True)
    test_client, session_factory = client
    registered = test_client.post(
        "/api/v1/auth/register", json={"email": "retention@example.com", "password": "password123"}
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True})

    payload = {"image": ("skin.png", _quality_png_bytes(), "image/png")}
    scan = test_client.post("/api/v1/skin/scan", headers=headers, files=payload)
    assert scan.status_code == 200
    assert scan.json()["status"] != "QUALITY_REJECTED"

    from backend.app.db.models import ScanImage

    with session_factory() as db:
        assert db.query(ScanImage).count() == 0

    test_client.put("/api/v1/consents/IMAGE_HISTORY_STORAGE", headers=headers, json={"granted": True})
    second = test_client.post("/api/v1/skin/scan", headers=headers, files=payload)
    assert second.status_code == 200
    assert second.json()["status"] != "QUALITY_REJECTED"
    with session_factory() as db:
        assert db.query(ScanImage).count() == 1


# --- development seed guard ------------------------------------------------------


def test_seed_refuses_to_run_outside_development(monkeypatch) -> None:
    from backend.app.core import config
    from backend.app.db import seed as seed_module

    monkeypatch.setattr(config.get_settings(), "app_env", "production")
    with pytest.raises(RuntimeError) as error:
        seed_module.seed()
    assert "development" in str(error.value)
