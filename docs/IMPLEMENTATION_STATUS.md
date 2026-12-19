# Implementation Status

> Last verified against the working tree on 2026-12-19, after the debt sprint
> (A1–A8) merged to `fix/debt-sprint`. Every claim below was checked by reading
> the code or running a command; the commands are named where a claim is
> non-obvious.
>
> Status vocabulary: **Done** (verified by a test or command) · **Partial**
> (exists but incomplete or unverified) · **Mock-only** (works only against a
> mock adapter) · **Not started**. Nothing here should be read as "complete" —
> the measured audit lives in `docs/TRACEABILITY.md`, built in M11.
>
> Numbers in this file: **81** `/api/v1` routes across **15** routers (82 OpenAPI
> operations; 86 entries in `app.routes`, which includes 4 documentation routes),
> **40** tables, **32** Next.js pages producing **32** build routes, **26** test
> files with **376** tests passing and 0 warnings.

## DONE

### Identity and access
- Argon2 password hashing, JWT access tokens with `sid`/`type`/`jti` claims, SHA-256-hashed rotating refresh tokens, and `user_sessions` rows so revocation takes effect on the next request rather than at expiry.
- httpOnly cookie auth with a path-scoped refresh cookie, plus double-submit CSRF (`X-CSRF-Token` against a readable cookie, constant-time compare, rotates on refresh).
- Backend role checks on every route: `require_roles()` and one typed dependency per role, with role requirements discoverable from the route table (`tests/test_rbac.py` pins the whole contract).
- Registration, login, second-factor login, refresh, logout, current-user, profile, skin-profile, consent, and account export/delete APIs.
- Concurrent duplicate-email registration answers a clean 409 instead of 500 (A1, `tests/test_register_race.py`).
- Session and device management: list devices, revoke one, revoke all others, revoke everything. "Sign out everywhere" clears the browser's cookies **server-side** (A5, `tests/test_signout_everywhere_cookies.py`, 14 tests) — the access cookie is httpOnly, so no JavaScript could delete it.
- Optional TOTP two-factor with a Fernet-encrypted secret, single-use codes, ten recovery codes, and an admin reset escape hatch.
- Password reset by emailed token, which revokes every live session on success.

### Data and schema
- SQLAlchemy 2.0 schema across 40 tables and six Alembic revisions, head `0006_verification`.
- `tests/test_migration_parity.py` (A7, 8 tests) compares a fresh `alembic upgrade head` against `Base.metadata` by reflection: tables both ways, column name/type **including length**, nullability, primary keys, foreign keys **including `ondelete`**, and uniqueness.
- `alembic/README` documents the rule (name columns explicitly), the debt it is written against, and the SQLite specifics.
- No `datetime.utcnow()` anywhere in the repository, guarded by an AST scan plus a warning assertion (A6, `tests/test_no_naive_utc.py`, 10 tests). The 474 warnings in the test run were all from `python-jose` 3.3.0; raising the floor to `>=3.4` took them to **0**.

### Scanning and AI boundary
- Deterministic image-quality gate and a class-map-driven predictor boundary.
- Every mock scan result carries `is_mock=true`; without an approved checkpoint a scan answers `MODEL_UNAVAILABLE` rather than inventing a result.
- Model registration and admin-controlled activation/retirement, each writing an audit row.
- Scan report and history UI with a confidence category, a not-a-medical-diagnosis notice rendered from translated copy, and user-owned deletion.

### Marketplace, seller, community, notifications
- Cart, checkout, order history; seller application, listing, and the admin approve/reject queue that actually grants the `SELLER` role.
- A pending seller applicant can read their own application status (A2).
- Checkout with a cart item whose product is gone refuses with 409 and names the items, rather than silently charging for a different basket (A3, `tests/test_checkout_vanished_product.py`).
- Community posts, comments, and reports; a moderator can list reports.
- Notification list and preference read.

### Frontend
- Next.js 15 App Router, React 19, TypeScript 5.8.3. 32 pages build.
- Design system with loading/empty/error states, `prefers-reduced-motion` and `prefers-contrast` honoured, visible focus rings, skip link, and `aria-live` regions.
- Bangla and English dictionaries at key parity, enforced by a build-time guard (`frontend/scripts/check-i18n.mjs`) wired to `prebuild`. **The Bangla is machine-translated and unreviewed by a human speaker.**
- Refresh-on-401 interceptor with a single in-flight refresh and one retry, plus a shared `UserProvider` replacing per-page `/auth/me` calls (A4).
- `/reviews` is an honest placeholder that says the feature does not exist.

### Packaging
- `.dockerignore` (A8) keeps the build context to the source. Without it `docker build .` sent 1.9 GB to the daemon and would have baked 418 MB of smoke-run checkpoints into the image.
- `docker/backend.Dockerfile` copies `alembic.ini` and `alembic/`, runs `alembic upgrade head` before `uvicorn`, runs as a non-root user, and creates the storage directory that user needs.
- The container healthcheck reads the readiness **body**, because `/api/v1/health/ready` answers HTTP 200 with `{"status": "degraded"}` when the database is unreachable.

## PARTIAL

| Area | What exists | What is missing |
|---|---|---|
| Model inference | Torch loading, evaluated-artifact checks, calibration metadata, uncertainty thresholds, registry activation, and a **release gate** (`ai/evaluation/gate.py`) enforced at activation, in the loader and in source resolution | No real checkpoint is active: no materialized dataset or training run is in this repository. Every scan is mock or `MODEL_UNAVAILABLE`. **No model can be activated at all**, because every threshold in `config/eval_gates.yaml` is `null` and its status is `PLACEHOLDER_OWNER_MUST_SET` — the owner must choose the numbers. `per_skin_tone`, `per_lighting` and `abstention_rate` cannot be filled by `ai/training/train.py`: SkinDisNet carries no group labels and the harness evaluates a checkpoint rather than running the abstaining predictor. No test exercises the torch path below the governance checks, because no artifact can pass the gate. |
| Migrations vs models | The parity test guards 4 of 6 revisions | `0001_initial` and `0003_marketplace_community` call `Base.metadata.create_all`, so for any table they create the migration and the models run the same code and the test **cannot fail**. Rewriting them is TODO(M9). The test compares structure, not data, and only SQLite is exercised. |
| Docker | Image can migrate, is non-root, has a working healthcheck | **Never built** — Docker was unavailable on the machine these files were written on, so neither `docker compose config` nor `docker build` ran. `requirements-app.txt` uses `>=` floors, not pins. A multi-replica deploy still needs a migrate job instead of the `CMD`. |
| Audit coverage | 17 audit actions across login, consent, scans, sessions, 2FA, verification, seller decisions and model lifecycle | **No audit row is written for anything that moves money** — there is no `record_audit` call anywhere in `backend/app/marketplace/`, `backend/app/seller/` or `backend/app/community/`. Order creation, payment, and listing creation are unaudited. M5/M6 require this. |
| Rate limiting | 21 buckets declared, 18 of them actually called: login, register, refresh, reset, 2FA, verification, scan, export, delete and session revocation | In-process fixed-window only: it protects one Uvicorn worker and is lost on restart. A Redis-backed limiter behind an interface is M9. **Three declared buckets have no call site at all** — `scanner_inspect`, `community_post` and `community_comment` are in `LIMITS` and never passed to `rate_limit_check`, so posting and OCR are effectively unlimited today. |
| Scan image retention | Private local storage, per-scan deletion, and unlinking on account deletion | No object-storage adapter, no signed URLs, no expiry job, and no deletion-request propagation to storage. C7. |
| Storage | Local disk under `storage/private`; the image creates and chowns it | No S3-compatible adapter. In the image the directory is not a volume, so anything written is lost when the container is removed. |
| Seller portal | Apply, read own status, list and create listings | A listing is created `PENDING_REVIEW` and **there is no admin approve-product endpoint**, so no listing can ever leave that state. Stock is never read or decremented by cart or checkout. No payouts, no fulfilment. |
| Community | Posts, comments, reports; moderators can list reports | **There is no moderation write path at all**: no endpoint sets a post to hidden or removed, and no report is ever closed. Posts default to `PUBLISHED` and are publicly readable. M7 requires reporting, rate limits and a moderation queue *before* posting is enabled. |
| Notifications | List and preference read | Read-only. Nothing creates a `Notification` outside the seed, there is no mark-as-read, and no endpoint writes `NotificationPreference` — so a user cannot opt out of anything. No scheduler, no worker, no quiet hours. M8. |
| Recommendations | `/routine` buckets owned products by `routine_role` | Deterministic role-matching only. `IngredientRule` rows are created by the seed and **never read by any code**. Reason codes are hardcoded strings, not persisted decisions. |
| Product administration | Admin can create a product and its brand/category | No ingredient administration. `POST /products` does not link ingredients. |
| Scanner | Barcode and OCR adapters with graceful `OCR_UNAVAILABLE` fallback | `pyzbar`, `paddleocr` and `pytesseract` are lazily imported and absent from `requirements-app.txt`; a real OCR run needs them installed. |
| Weather | `ManualWeatherProvider` behind an adapter interface | Manual snapshots only; no live provider is wired. |
| Admin portal | Summary, users, products, datasets, models, audit, seller queue | Approvals and moderation are limited to sellers. No product approval, no model comparison UI, no kill switches. |

## MOCK-ONLY

Nothing below has a real provider wired. Every one is behind an adapter whose default is a mock, which is the correct shape — but none of them has been exercised against a third party.

- **Payments.** `MockPaymentProvider` only. Checkout returns `MOCK_SUCCEEDED`. No webhook receiver, no signature check, no replay protection, no idempotency key.
- **Messaging.** Email and SMS senders print to the console in development and refuse to emit elsewhere, so email/phone verification cannot actually deliver a code.
- **Weather.** Manual snapshots.
- **OCR.** Optional local libraries, not installed in the API image.
- **LLM explanations.** `ai/llm/` implements a deterministic explanation and an Ollama provider, but **no route calls it** — the only importer in the repository is `tests/test_optional_services.py`.
- **Scan results.** `DEV_MOCK_AI=true` is the only way the API image returns a scan result at all, because it ships no torch.

## NOT STARTED

- Authenticated password **change** (there is a reset flow, but no endpoint that takes the current password and sets a new one).
- Subscriptions.
- Reviews: no table, no endpoint, no verified-purchase gate.
- Order state machine. `Order.status` is set once from the payment result and never transitions; there are no illegal-transition tests. Money is stored as `Float`, not integer minor units, and there is no ledger and no reconciliation test. M4.
- Redis, a background worker, a scheduler, a reverse proxy, TLS, backups, monitoring, and CI.
- Browser E2E tests (M10), the traceability audit and launch blockers (M11), and the M12 hardening set: PWA, performance budget, accessibility pass, load tests, threat model, retention jobs, feature flags, release process.
- Production secret management and comprehensive security hardening.

## Known gaps worth naming

- **No sign-out button exists in the UI.** `nav.signOut` is present in both dictionaries and no component renders it; the only way to sign out today is `/sessions` → "Sign out everywhere". A normal sign-out affordance in `WorkspaceNav` is owed.
- **`cryptography` is imported directly but installed transitively** via `python-jose[cryptography]`. `backend/app/core/crypto.py` imports it at module level, so if jose ever drops that extra, 2FA encryption fails at import with no earlier signal.
- **Posting is enabled before moderation exists.** This is the M7 ordering requirement stated as a fact about the tree, not as a plan.
