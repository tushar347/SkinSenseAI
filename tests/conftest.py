from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api import ratelimit
from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app


@pytest.fixture(autouse=True)
def clear_rate_limits():
    """The limiter is process-global, so counters must not leak between tests.

    TODO(M9): replace the in-process limiter with a Redis-backed one. Keying by
    IP is unsafe for Bangladeshi mobile carriers, which put many subscribers
    behind one NAT address, so the keyed limit must become per-account.
    """
    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture()
def client(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'shared-test.db'}", connect_args={"check_same_thread": False})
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
