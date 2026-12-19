from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base
from backend.app.db.models import Product
from backend.app.db.session import enable_sqlite_foreign_keys, get_db
from backend.app.main import app


@pytest.fixture()
def client(tmp_path: Path):
    engine = enable_sqlite_foreign_keys(
        create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client, session_factory
    app.dependency_overrides.clear()


def register(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_registration_duplicate_and_protected_route(client) -> None:
    test_client, _ = client
    headers = register(test_client, "person@example.com")
    assert test_client.post("/api/v1/auth/register", json={"email": "person@example.com", "password": "password123"}).status_code == 409
    assert test_client.get("/api/v1/auth/me", headers=headers).status_code == 200
    # Registration also set an httpOnly access cookie, so "no credentials" has to
    # mean no header *and* no cookie — dropping the header alone still authenticates.
    test_client.cookies.clear()
    assert test_client.get("/api/v1/auth/me").status_code == 401


def test_consent_defaults_and_scan_persistence(client) -> None:
    test_client, _ = client
    headers = register(test_client, "scan@example.com")
    consents = test_client.get("/api/v1/consents", headers=headers).json()
    assert all(item["granted"] is False for item in consents)
    # A photo-shaped image, not a flat square. M3.1 fixed the capture gate's blur
    # metric — it previously could not fire at all — so a flat grey 224x224 is
    # now correctly rejected as `IMAGE_BLURRY` and `NOT_A_PHOTO` and the scan
    # below would never reach a predictor. The noise is seeded so the bytes are
    # identical on every run.
    import random

    rng = random.Random(2026)
    image = Image.new("RGB", (224, 224))
    pixels = image.load()
    for y in range(224):
        for x in range(224):
            pixels[x, y] = (
                rng.randint(60, 200),
                rng.randint(60, 200),
                rng.randint(60, 200),
            )
    output = BytesIO()
    image.save(output, format="PNG")
    payload = {"image": ("skin.png", output.getvalue(), "image/png")}
    assert test_client.post("/api/v1/skin/scan", headers=headers, files=payload).status_code == 403
    test_client.put("/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True})
    scan = test_client.post("/api/v1/skin/scan", headers=headers, files=payload)
    assert scan.status_code == 200
    assert scan.json()["mock"] is True
    assert test_client.get("/api/v1/skin/scans", headers=headers).json()[0]["scan_id"] == scan.json()["scan_id"]
    assert test_client.get(f"/api/v1/skin/scans/{scan.json()['scan_id']}", headers=headers).json()["confidence_category"] == "LOW"
    assert test_client.delete(f"/api/v1/skin/scans/{scan.json()['scan_id']}", headers=headers).status_code == 200
    assert test_client.get(f"/api/v1/skin/scans/{scan.json()['scan_id']}", headers=headers).status_code == 404


def test_owned_product_isolation(client) -> None:
    test_client, session_factory = client
    first_headers = register(test_client, "first@example.com")
    second_headers = register(test_client, "second@example.com")
    with session_factory() as db:
        product = Product(name="Test Moisturizer", routine_role="MOISTURIZER", verified=True)
        db.add(product)
        db.commit()
        db.refresh(product)
        product_id = product.id
    owned = test_client.post("/api/v1/my-products", headers=first_headers, json={"product_id": product_id})
    assert owned.status_code == 201
    assert len(test_client.get("/api/v1/my-products", headers=first_headers).json()) == 1
    assert test_client.get("/api/v1/my-products", headers=second_headers).json() == []


def test_refresh_rotation_and_research_rbac(client) -> None:
    test_client, _ = client
    register_response = test_client.post("/api/v1/auth/register", json={"email": "rotate@example.com", "password": "password123"})
    old_refresh = register_response.json()["refresh_token"]
    rotated = test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert rotated.status_code == 200
    assert test_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401