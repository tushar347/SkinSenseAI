# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not yet use Semantic Versioning for releases; `v0.1.0-baseline`
marks the imported starting codebase, not a shipped product.

## [Unreleased]

### Added
- **Session and device management** (`backend/app/api/sessions.py`). Users can list their signed-in devices and revoke one, all others, or every session. Access tokens carry the session they belong to, so revocation takes effect on the next request instead of when the token expires.
- `frontend/app/sessions/page.tsx` — the device list, with per-device and bulk sign-out.
- `alembic/versions/0004_session_devices.py` — `user_agent`, `ip_address` and `last_used_at` on `user_sessions`.
- **httpOnly cookie authentication** (`backend/app/api/cookies.py`). The access and refresh tokens are no longer readable by JavaScript, so an XSS bug cannot hand over both credentials. The refresh cookie is path-scoped to `/api/v1/auth`.
- **Double-submit CSRF protection.** Cookie-authenticated `POST`/`PUT`/`PATCH`/`DELETE` requests must carry an `X-CSRF-Token` header matching the readable CSRF cookie, compared in constant time. The token rotates on refresh.
- `backend/app/api/rbac.py` — one typed dependency per role, with role requirements discoverable from the route table.
- `backend/app/api/audit.py` — a single audit write path that redacts credential-shaped keys and never raises into the request.
- `backend/app/api/privacy.py` — `GET /api/v1/account/export` (own data only) and `DELETE /api/v1/account` (hard delete, password re-check, stored images unlinked, audit row survives).
- `backend/app/core/logging.py` — structured JSON logging, `X-Request-ID` on every request, one global error envelope.
- `backend/app/api/uploads.py` — magic-byte image sniffing, size limits, client filenames ignored for storage keys.
- `backend/app/api/ratelimit.py` — fixed-window limits on login, register, refresh, password reset, scan, export and deletion.
- `/api/v1/health/ready` — a readiness probe that verifies the database answers.
- `frontend/app/routine/page.tsx`, `frontend/app/about/page.tsx`.
- `docs/ROADMAP.md` — modules M0–M11 with goals, tasks and done-when checklists.
- `docs/BRANCHING.md` — branch model, commit rules, never-commit list.
- `docs/DEPLOYMENT.md` — current state, planned production topology, pre-deploy gate.
- `docs/AI_DATA_STRATEGY.md` — datasets, model suite plan, fairness commitments, guardrails.
- `CHANGELOG.md` — this file.
- Expanded `docs/ARCHITECTURE.md` and `docs/SECURITY.md`; the previous text of both is preserved verbatim at the end of each file and in git history.
- `.gitignore` extended additively for secrets, databases, image folders, model checkpoints, caches, logs, build output, agent working state and backups.

### Changed
- `frontend/lib/api.ts` rewritten: `credentials: "include"`, an `ApiError` carrying the HTTP status, the CSRF header echoed from the cookie on unsafe methods, and an `apiUpload()` multipart helper. Twelve pages no longer read or write `localStorage`.
- `backend/app/auth.py::get_current_user` takes a `Request` and enforces CSRF for cookie-authenticated unsafe requests. `Bearer` headers still work and take precedence, so the OpenAPI docs and non-browser clients are unaffected.
- `backend/app/db/session.py` — SQLite `PRAGMA foreign_keys` is now enabled per connection, so the `ON DELETE CASCADE` / `SET NULL` declared on 17 user-owned columns actually run.
- `ai/training/train.py` — class-name ordering bug fixed; the training run now reaches `COMPLETED` and writes every artifact.
- `ai/inference/service.py` — model resolution order is ACTIVE registry row → `AI_MODEL_PATH` → dev mock, with `mock: true` reported explicitly.
- `backend/app/db/seed.py` refuses to run outside development; `DEV_SEED_PASSWORD` overrides the sample constant; the password is no longer printed.
- `README.md` rewritten as a product README with an honest per-feature status table. The previous README is preserved in git history and in the backup folder.

### Fixed
- **Revoking a session did not revoke it.** The row was marked `revoked_at`, but the access token already issued kept working until it expired. Tokens now carry a session id and the session must be live.
- **An expired session still authenticated.** The expiry check existed only in `/auth/refresh`.
- **`/api/v1/auth/logout` did nothing for a bearer caller.** It matched only on the refresh-token hash, which an `Authorization`-only request does not send. It now falls back to the access token's session id.
- **Session ordering was ambiguous.** SQLite's `CURRENT_TIMESTAMP` has one-second resolution, so sessions created in the same second came back in an arbitrary order and the session cap evicted an arbitrary one.
- **422 responses became 500s.** Pydantic v2 puts the original exception instance in `exc.errors()[i]["ctx"]`, which the JSON encoder cannot serialize.
- **`Retry-After` was dropped on 429.** The global HTTP exception handler discarded the headers the raiser had set.
- **SQLite foreign keys were silently off**, so deleting a user left orphaned scans, consents, orders, sessions and community rows.
- **Password-reset tokens were returned in the response body**, which defeated the point of a reset flow.
- **`frontend/app/skin-check/page.tsx` sent no `Authorization` header**, so every upload returned 403.

### Known issues
- No servable model checkpoint exists; scans return mock results. No real dataset training run has been attempted.
- The rate limiter is in-process and keyed by IP, which is unsafe behind Bangladeshi carrier NAT and wrong for multi-worker deployment.
- `alembic/versions/0001_initial.py` and `0003_marketplace_community.py` build tables from live `Base.metadata` instead of explicit `op.create_table`, so a future model change silently changes what those migrations do. This is no longer hypothetical: `0004_session_devices` had to be written defensively because of it.
- The frontend has no refresh-on-401 retry; an expired access cookie sends the user to `/login`.
- No email/phone verification and no 2FA.

## [v0.1.0-baseline] — 2026-12-19

### Added
- Imported the existing SkinSense AI 2.0 codebase as the starting baseline: research package (manifests, reports, training scripts, model registry CLI), FastAPI backend with auth/RBAC/consent/scans/catalog/marketplace/community/seller/notifications/weather/scanner routers, SQLAlchemy models with three Alembic revisions, Next.js 15 frontend, and a pytest suite.

[Unreleased]: https://github.com/tushar347/SkinSenseAI/compare/v0.1.0-baseline...HEAD
[v0.1.0-baseline]: https://github.com/tushar347/SkinSenseAI/releases/tag/v0.1.0-baseline
