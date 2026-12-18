from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import get_settings


def enable_sqlite_foreign_keys(target: Engine) -> Engine:
    """Turn on SQLite foreign-key enforcement for every connection.

    SQLite ships with `PRAGMA foreign_keys` **off**, so the `ondelete="CASCADE"`
    and `ondelete="SET NULL"` declared on 17 user-owned columns were silently
    inert: deleting a user left orphaned scans, consents, orders and community
    rows behind. The pragma is per-connection, so it has to be set on connect
    rather than once at startup.

    No-op for non-SQLite engines, where the database enforces this itself.
    """
    if target.dialect.name != "sqlite":
        return target

    @event.listens_for(target, "connect")
    def _set_pragma(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return target


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = enable_sqlite_foreign_keys(
    create_engine(settings.database_url, connect_args=connect_args, future=True)
)
SessionLocal = sessionmaker(bind=engine, class_=Session, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()