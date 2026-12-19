# Deployment

> **Current state: not production-ready.** This document separates what exists
> today from the planned production topology. Status vocabulary: **Done**
> (verified), **Partial**, **Mock-only**, **Planned**.

## What exists today

| Item | Status | Notes |
|---|---|---|
| Backend Dockerfile | Partial | `docker/backend.Dockerfile` copies `alembic.ini`, `alembic/`, `backend/`, `ai/`, `config/` and installs `requirements-app.txt` + `psycopg[binary]` (no torch). Its `CMD` runs `alembic upgrade head` before `uvicorn`, and it runs as a non-root user (uid 10001) with `/app/storage/private` created and owned by that user. It **cannot run real inference**: without torch a scan answers `MODEL_UNAVAILABLE`. See "The torch decision" at the bottom of the Dockerfile. **Not built** — Docker was unavailable on the machine this was written on. |
| `docker-compose.yml` | Partial | PostgreSQL 16 + backend. Postgres has a `pg_isready` healthcheck and the backend `depends_on` it with `condition: service_healthy`, because the backend's command starts with a migration and bare `depends_on` only waits for the container to exist. No Redis, no worker, no reverse proxy, no frontend service. **Validated by parsing with PyYAML, not by `docker compose config`** — see the verification note below. |
| `.dockerignore` | Done | Keeps the build context to the source. Without it `docker build .` sent 1.9 GB to the daemon — 985 MB `training_data/`, 418 MB of untracked smoke-run checkpoints under `ai/models/`, 358 MB `frontend/node_modules/` — and `COPY ai ./ai` would have baked the checkpoints into the image. Docker does not read `.gitignore`. |
| SQLite local path | Done | Default `DATABASE_URL=sqlite:///./skinsense.db`; works out of the box for local development. |
| PostgreSQL path | Partial | Compose provides a database; the backend has not been exercised against it in this repository. The `psycopg` driver is installed in the image, but every migration and every test in this repository runs against SQLite. |
| Alembic migrations | Partial | Six revisions exist. `0001_initial` and `0003_marketplace_community` call `Base.metadata.create_all()` against the current models, so a fresh `alembic upgrade head` builds today's schema rather than replaying history — and `tests/test_migration_parity.py` therefore cannot fail for any table those two create. |
| Dev seed | Done | `python -m backend.app.db.seed` creates clearly labeled development-only accounts and sample catalog rows. |
| Storage | Partial | Local disk under `storage/private`. No S3-compatible adapter. In the image the directory is created at build time and owned by the runtime user; it is **not** a volume, so anything written there is lost when the container is removed. `STORE_SCAN_IMAGES` defaults to false and compose does not set it. |
| Frontend build | Partial | `npm run build` exists; no frontend Dockerfile. |
| Reverse proxy, TLS, backups, monitoring | Planned | See below. |

### Verification note — what was and was not run

Docker was **not available** on the machine these files were written on
(`docker: command not found`), so:

- `docker compose config` was **not** run. `docker-compose.yml` was validated by
  parsing it with PyYAML, which confirms it is well-formed YAML with the expected
  services, build context, healthcheck and `depends_on` condition. It does not
  confirm Docker accepts the schema.
- `docker build` was **not** run. The image's **contents** were verified by
  simulation: a scratch directory holding exactly the files the Dockerfile
  `COPY`s, with `alembic upgrade head` reaching `0006_verification`.
- The image's **dependency set** was verified separately, in a clean virtual
  environment holding exactly `requirements-app.txt` + `psycopg[binary]` and
  nothing else. That was necessary because the first simulation ran on the host
  interpreter, which has the full `requirements.txt` installed and so could not
  have detected a missing dependency. In the clean environment: the app imports,
  the upgrade reaches head, `torch`/`torchvision`/`timm` are absent by
  `importlib.util.find_spec`, and a scan answers `MODEL_UNAVAILABLE` with
  `is_mock: false`.
- The `HEALTHCHECK` command was run against a real uvicorn server in both states:
  exit 0 with a migrated database, exit 1 with a dead `postgresql+psycopg://`
  URL. A probe that checked only the HTTP status code exited **0** against the
  dead database, because `/api/v1/health/ready` answers 200 with
  `{"status": "degraded"}`.

What this does **not** establish: that the image builds, that the layers cache as
intended, that the non-root user can actually write to `/app/storage/private` in a
real container, or that the compose stack starts. A first `docker compose up
--build` on a machine with Docker is still owed, and is the first item in the
launch blockers.

## Local development

```powershell
# Python 3.12 is the interpreter that has the stack installed.
py -3.12 -m pip install -r requirements.txt
copy .env.example .env          # then edit values locally; never commit .env
py -3.12 -m alembic upgrade head
py -3.12 -m backend.app.db.seed
py -3.12 -m uvicorn backend.app.main:app --reload --port 8000

# second terminal
cd frontend
npm install
npm run dev                     # http://localhost:3000
```

Docker, optional:

```powershell
docker compose up --build       # PostgreSQL + backend on :8000
```

## Environment variables

Names only. Values live in your own `.env`; `.env.example` holds safe placeholders.

`APP_ENV`, `DATABASE_URL`, `SECRET_KEY`, `FRONTEND_URL`, `DEV_MOCK_AI`,
`STORE_SCAN_IMAGES`, `LOCAL_STORAGE_PATH`, `AI_MODEL_PATH`, `AI_MODEL_VERSION`,
`OLLAMA_ENABLED`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `MAX_UPLOAD_BYTES`,
`NEXT_PUBLIC_API_URL`.

## Planned production topology

```mermaid
flowchart LR
    U["Browser"] --> RP["Reverse proxy<br/>Nginx or Caddy<br/>TLS + security headers"]
    RP --> FE["Frontend<br/>Next.js"]
    RP --> API["Backend<br/>FastAPI / Uvicorn"]
    API --> PG[("PostgreSQL")]
    API --> RD[("Redis<br/>cache + rate limits + queue")]
    API --> S3[("S3-compatible<br/>private bucket")]
    API --> EXT["Payment / shipping /<br/>weather / messaging adapters"]
    WK["Background worker<br/>scheduler + notifications"] --> PG
    WK --> RD
    WK --> EXT
```

### Planned steps (M9)

1. ~~Backend Dockerfile that includes `alembic/`~~ — **done in the debt sprint**,
   with `alembic.ini` as well, which is not optional: without it alembic exits with
   `FAILED: No config file 'alembic.ini' found`. `manifests/` was deliberately left
   out, because nothing the API imports reads it — only `ai/training/train.py`
   does, and that belongs in a training image. A **pinned** dependency set is
   still owed; `requirements-app.txt` uses `>=` floors, so a rebuild months from
   now resolves different versions.
2. An **inference** image (torch + a checkpoint mounted at runtime or fetched at
   start, behind an internal adapter) — TODO(M3). Until it exists, the API image
   can only answer a scan through `DEV_MOCK_AI=true`, and every such result
   carries `is_mock=true`.
3. A **migrate job** instead of `alembic upgrade head && uvicorn` in the CMD —
   TODO(M9). With one replica the single process is the right shape; with N
   replicas a rolling deploy runs the migration N times against one database, and
   alembic's `version_num` update is not idempotent under concurrency.
4. Frontend Dockerfile with a production Next.js build.
5. `docker-compose.yml` with PostgreSQL, Redis, a worker, the reverse proxy, and healthchecks for every service.
6. Dev / staging / prod environment templates. Prod must fail fast on a default `SECRET_KEY`.
7. Storage adapter: local disk in dev, S3-compatible in prod, always private.
8. Database backup and restore scripts, plus a documented migration procedure.
9. Hardening: CORS allowlist, security headers, secrets management, rate limits, offline dependency audit.
10. Observability: structured log format, error-tracking hook, basic metrics.
11. A step-by-step VPS guide, a runbook, API docs and a launch checklist.

## Before any deployment

- [ ] `docker compose up --build` has been run at least once on a machine with
      Docker, and the API has answered a request through it. The image in this
      repository has never been built — see the verification note above.
- [ ] Every item in the "Planned hardening" list of `docs/SECURITY.md` is implemented.
- [ ] `docs/LAUNCH_BLOCKERS.md` is empty of blocking items, or each remaining item is explicitly accepted by the owner.
- [ ] Legal texts are reviewed by a lawyer (they are currently placeholders marked "NEEDS LAWYER REVIEW").
- [ ] A model passes `config/eval_gates.yaml`. The gate is implemented (`ai/evaluation/gate.py`) and enforced, but **every threshold in the shipped file is `null` and `status` is `PLACEHOLDER_OWNER_MUST_SET`, so no model can be activated until the owner chooses numbers** — and the owner must also flip the sentinel to `ACTIVE`, so a half-edited file cannot start passing by accident.
- [ ] An independent security review has been performed.

**Do not deploy to production until the above is true.** No deploy has been
performed from this repository, and none is authorized by this document.
