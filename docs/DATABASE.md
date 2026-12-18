# Database

The application uses PostgreSQL in the complete environment and SQLite for the simplest local development path. SQLAlchemy models live under `backend/app/db/models.py`; Alembic migrations are under `alembic/`.

Implemented areas include users and sessions, profiles, skin scans and quality results, products and ingredients, owned products, consents, dataset/model registries, experiments, and audit logs. Raw dataset images remain outside PostgreSQL; registry records store metadata only.

Run `alembic upgrade head` before starting the backend. Run `python -m backend.app.db.seed` for development-only accounts and catalog records.
