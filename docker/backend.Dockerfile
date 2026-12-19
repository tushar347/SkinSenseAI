# API-only image. It serves HTTP and runs migrations. It does **not** do model
# inference: torch is not installed, and that is a decision rather than an
# omission. See "The torch decision" below.
#
# Build:  docker build -f docker/backend.Dockerfile -t skinsense-api .
# Run:    docker run -p 8000:8000 --env-file .env skinsense-api

FROM python:3.12-slim

# PYTHONUNBUFFERED so a crash's last log line is not lost in the pipe buffer.
# PYTHONDONTWRITEBYTECODE because the container filesystem is disposable and
# `.pyc` files only make the image bigger.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Dependencies first, so a source-only change reuses the cached layer.
#
# `psycopg[binary]` is installed here rather than pinned in
# `requirements-app.txt` because it is a *deployment* choice: the API image talks
# to PostgreSQL, while the test suite and a local run use SQLite. Putting it in
# the requirements file would make every contributor install a Postgres driver
# they do not use. It is not optional for this image though — without it the
# `postgresql+psycopg://` URL in `docker-compose.yml` fails at connect time.
COPY requirements-app.txt ./
RUN pip install --no-cache-dir -r requirements-app.txt psycopg[binary]

# `alembic.ini` and `alembic/` are what make `alembic upgrade head` possible
# inside the image. Without them the container can serve requests against a
# database it cannot create, and the only way to migrate is from the host — which
# does not work when the database is only reachable from the compose network.
#
# `alembic.ini` is not optional: without it alembic exits with
# "No config file 'alembic.ini' found". Verified by running the upgrade in a
# copy of exactly the files this image ships.
COPY alembic.ini ./
COPY alembic ./alembic

# `config/class_map.json` is read by `ai/inference/service.py` at import time, so
# a missing `config/` breaks the app rather than degrading it.
COPY backend ./backend
COPY ai ./ai
COPY config ./config

# The runtime user is not root. Nothing in `/app` needs to be writable for the
# API to serve requests, with one exception that is easy to get wrong:
#
# `LOCAL_STORAGE_PATH` defaults to `storage/private`, a path **relative to the
# working directory**, and `backend/app/api/routes.py` does
# `settings.local_storage_path.mkdir(parents=True, exist_ok=True)` before writing
# a scan image. Under a non-root user that mkdir fails with `PermissionError`
# against a root-owned `/app`, so every scan taken with `STORE_SCAN_IMAGES=true`
# would return a 500.
#
# The directory also has to exist for a reason that predates the non-root user:
# `main.py` computes `storage_ok` from `local_storage_path.parent.exists()`, and
# `.dockerignore` excludes `storage/` from the build context, so an image that
# does not create it here reports `status: "degraded"` from `/health` for the
# life of the container — verified with `LOCAL_STORAGE_PATH` pointed at a
# nonexistent path, which returned `{'status': 'degraded', ..., 'storage':
# 'unavailable'}`.
#
# It is deliberately **not** a volume. `STORE_SCAN_IMAGES` defaults to false and
# `docker-compose.yml` does not set it, so nothing is written here in the
# development stack; adding a volume for it would be machinery for a case that
# does not occur. Images written here live in the container's writable layer and
# are gone when it is removed, which is the right default for a scan image under
# a consent regime.
RUN useradd --create-home --uid 10001 skinsense \
    && mkdir -p /app/storage/private \
    && chown -R skinsense:skinsense /app/storage
USER skinsense

EXPOSE 8000

# `/api/v1/health/ready` runs `SELECT 1` against the real database, so a healthy
# container means a reachable database. `/health` only proves the app imported.
# No curl in the slim image, so this uses the interpreter that is already there.
#
# The probe checks the **body**, not the status code. `/health/ready` answers
# `200` with `{"status": "degraded", "database": "error: ..."}` when the database
# is unreachable — verified against a dead `postgresql+psycopg://127.0.0.1:1/`
# URL, which returned HTTP 200 with `database: error: OperationalError`. A probe
# that only checked `.status == 200` would therefore call the container healthy
# while every request 500s, which is the opposite of what a readiness probe is
# for. `tests/test_foundation.py` asserts the 200-and-degraded behaviour, so this
# is the endpoint's contract, not a bug being worked around here.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import json,sys,urllib.request; sys.exit(0 if json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=4))['status'] == 'ok' else 1)"

# Migrations run **before** uvicorn, not as a separate compose service.
#
# Two containers racing `alembic upgrade head` against one database is a real
# failure mode, and the usual fixes (a lock, `depends_on` conditions, an init
# container) all add machinery to solve a problem a single process does not have.
# The cost of doing it here is that a rolling deploy of N replicas runs the
# migration N times, and alembic's `version_num` update is not idempotent under
# concurrency — so a multi-replica deployment still needs a migrate job. That is
# recorded as a TODO rather than pretended away.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000"]

# --- The torch decision -------------------------------------------------------
#
# **This image does not ship torch, and that is deliberate.**
#
# `requirements-app.txt` has no torch/torchvision, and `ai/inference/` imports
# them lazily — `preprocessing.py` documents this in its own docstring and
# `TorchSkinPredictor._load` does `import torch` inside the method. So the API
# image runs with a predictor that returns `MODEL_UNAVAILABLE` rather than a
# broken import.
#
# Verified in a clean virtual environment holding exactly what this image
# installs (`requirements-app.txt` + `psycopg[binary]`), with `torch`,
# `torchvision` and `timm` confirmed absent by `importlib.util.find_spec`:
# the app imported, `alembic upgrade head` reached `0006_verification`, and a
# scan answered `MODEL_UNAVAILABLE | Approved model checkpoint or metadata is
# missing.` with `is_mock: False`.
#
# An earlier version of this comment said "the app imported with all 86 routes",
# citing a run on the *host* interpreter. That number is not reproducible here
# and should not be read as a regression if it changes: `len(app.routes)` is
# 86 on FastAPI 0.115 (82 `APIRoute` + 4 docs routes, routers flattened) and
# 22 on FastAPI 0.168 (3 `APIRoute` + 4 docs + 15 `_IncludedRouter`). The
# **OpenAPI operation sets are identical** — 82 operations in both, symmetric
# difference empty — and a `POST /api/v1/auth/register` in the clean environment
# reached the database, which is the thing that actually matters. Count
# operations, not `app.routes`.
#
# The reason is size and rotation. A CPU torch wheel is roughly 200 MB on top of
# a ~180 MB base, and every inference image would carry a checkpoint that cannot
# be rotated or revoked once it is baked in — the same objection that keeps
# `ai/models/` out of the build context in `.dockerignore`.
#
# The intended shape, not yet built:
#
#   * `docker/backend.Dockerfile`  — this file. API, migrations, no torch.
#   * `docker/inference.Dockerfile` — torch + a checkpoint mounted at runtime or
#     fetched at start, serving predictions behind an internal adapter.
#
# Until that image exists, `DEV_MOCK_AI=true` is the only way this container
# returns a scan result, and every such result carries `is_mock=true` so the UI
# cannot present it as real. Do not set `DEV_MOCK_AI=true` outside development:
# `Settings.validate_runtime()` refuses to start if you do.
#
# TODO(M3): build the inference image and the adapter that calls it.
# TODO(M9): a multi-replica deploy needs a migrate job instead of the CMD above.
