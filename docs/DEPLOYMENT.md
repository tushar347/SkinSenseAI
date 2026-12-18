# Deployment

> **Current state: not production-ready.** This document separates what exists
> today from the planned production topology. Status vocabulary: **Done**
> (verified), **Partial**, **Mock-only**, **Planned**.

## What exists today

| Item | Status | Notes |
|---|---|---|
| Backend Dockerfile | Partial | `docker/backend.Dockerfile` copies `backend/`, `ai/`, `config/` only — no `alembic/`, no `manifests/` — and installs `requirements-app.txt` (no torch). It cannot migrate and cannot run real inference. |
| `docker-compose.yml` | Partial | PostgreSQL 16 + backend. No Redis, no worker, no reverse proxy, no healthchecks, no frontend service. |
| SQLite local path | Done | Default `DATABASE_URL=sqlite:///./skinsense.db`; works out of the box for local development. |
| PostgreSQL path | Partial | Compose provides a database; the backend has not been exercised against it in this repository. |
| Alembic migrations | Partial | Three revisions exist. Two of them call `Base.metadata.create_all()` against the current models, so a fresh `alembic upgrade head` builds today's schema rather than replaying history. |
| Dev seed | Done | `python -m backend.app.db.seed` creates clearly labeled development-only accounts and sample catalog rows. |
| Storage | Partial | Local disk under `storage/private`. No S3-compatible adapter. |
| Frontend build | Partial | `npm run build` exists; no frontend Dockerfile. |
| Reverse proxy, TLS, backups, monitoring | Planned | See below. |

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

1. Backend Dockerfile that includes `alembic/`, `manifests/` and a pinned dependency set.
2. Frontend Dockerfile with a production Next.js build.
3. `docker-compose.yml` with PostgreSQL, Redis, a worker, the reverse proxy, and healthchecks for every service.
4. Dev / staging / prod environment templates. Prod must fail fast on a default `SECRET_KEY`.
5. Storage adapter: local disk in dev, S3-compatible in prod, always private.
6. Database backup and restore scripts, plus a documented migration procedure.
7. Hardening: CORS allowlist, security headers, secrets management, rate limits, offline dependency audit.
8. Observability: structured log format, error-tracking hook, basic metrics.
9. A step-by-step VPS guide, a runbook, API docs and a launch checklist.

## Before any deployment

- [ ] Every item in the "Planned hardening" list of `docs/SECURITY.md` is implemented.
- [ ] `docs/LAUNCH_BLOCKERS.md` is empty of blocking items, or each remaining item is explicitly accepted by the owner.
- [ ] Legal texts are reviewed by a lawyer (they are currently placeholders marked "NEEDS LAWYER REVIEW").
- [ ] A model passes `config/eval_gates.yaml` (thresholds are placeholders the owner must set).
- [ ] An independent security review has been performed.

**Do not deploy to production until the above is true.** No deploy has been
performed from this repository, and none is authorized by this document.
