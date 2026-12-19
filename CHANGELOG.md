# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not yet use Semantic Versioning for releases; `v0.1.0-baseline`
marks the imported starting codebase, not a shipped product.

## [Unreleased]


### Added
- **The customer experience, end to end** (M2). Every customer page now exists, renders its loading, empty and error states from shared components, and is available in Bangla and English. New pages: `/onboarding` (four steps), `/products`, `/products/[productId]`, `/cart`, `/checkout`, `/orders`, `/wishlist`, `/reviews`, and a `not-found.tsx`. Re-wired onto the design system and i18n: about, admin, admin/login, community, dashboard, forgot-password, history, layout, login, marketplace, notifications, home, profile, register, research, reset-password, routine, scanner, security, seller, seller/login, sessions, skin-check, skin-report, verification.
- `frontend/lib/useResource.ts` — one loading/error/data/refresh hook, so a page cannot forget its `aria-live` region or its reduced-motion-safe skeleton.
- `frontend/components/SkipLink.tsx` — the skip link is a client component inside `I18nProvider`, so the first thing a keyboard user reaches is in their language. The root layout keeps its `metadata` export. `components/AboutContent.tsx` uses the same split, because a `"use client"` page cannot export `metadata` and `/about` needs both.
- **Design system** (`frontend/app/styles.css`, `frontend/components/ui.tsx`) — blush pink, lavender and cream tokens, rounded cards, soft shadows, micro-animations, a mascot placeholder, skeletons, empty and error states. `prefers-reduced-motion` and `prefers-contrast: more` are honoured, focus rings are visible, and the shared components carry the accessibility roles (`role="status"` + `aria-live`, `role="meter"` + `aria-valuenow`).
- **Bangla and English dictionaries** (`frontend/i18n/en.json`, `frontend/i18n/bn.json`) — 567 keys in each. The key type is computed from `en.json`, so a typo in a `t()` call is a type error rather than a silent fallback. `frontend/scripts/check-i18n.mjs` runs on `prebuild` and fails the build on key parity, empty values, placeholder parity, unknown `t()` keys or excess depth. **The Bangla is machine-translated and needs human review before launch.**
- **Audit rows for login, consent change and scan delete** (`backend/app/api/routes.py`, `tests/test_audit_actions.py`). The audit write path already existed and was used by the model registry, account deletion, session revocation, the 2FA events, contact verification and seller approval — but three of the actions the privacy commitment names had no row at all, so "who changed this consent" and "who deleted that scan" were unanswerable. `LOGIN_SUCCEEDED` records the account and the method (`password`) and never the password. `CONSENT_CHANGED` records the purpose, the new value and the **previous** value, because "withdrawn" and "never granted" are different facts. `SCAN_DELETED` is written before the delete and carries only the scan id and whether an image was unlinked — the row outlives the scan, so copying the prediction into it would undo the deletion the user just asked for. A registration is not audited as a login: an account exists before it has ever signed in, and counting that would make the trail claim a sign-in that never happened. A **failed** login is deliberately logged rather than audited: writing a row costs a database round trip, so auditing only the failures of accounts that exist would make that path measurably slower than the unknown-email path and reintroduce exactly the timing difference the dummy-hash equalisation removes. A test pins the reasoning rather than the absence of a row.
- **Separate login pages per role** (`frontend/components/LoginForm.tsx`). `/login`, `/seller/login` and `/admin/login` are three doors onto one auth backend and share a single component, so the credential exchange and the second-factor step cannot drift apart. The pages differ only in where the browser lands afterwards; the server does **not** check which door was used, because a role is already discoverable by anybody who can sign in (`/api/v1/admin/summary` answers 403 for a customer and 200 for an admin), so a portal check would add no security while giving a mis-clicked portal the power to refuse a correct password.
- **Role-aware navigation** (`frontend/components/WorkspaceNav.tsx`, `frontend/lib/roles.ts`). Links appear only for the roles that can use them. Presentation only — every route still checks the role on the server.
- **Seller approval grants the role** (`backend/app/api/admin.py`, `tests/test_seller_approval.py`). Before this, `Seller.status` could never leave `PENDING` and nothing outside the development seed ever granted `SELLER`, so a real applicant could apply and then wait forever. `GET /api/v1/admin/sellers`, `POST /api/v1/admin/sellers/{id}/approve` and `.../reject` close that gap, both writing audit rows. Rejecting an approved seller does not remove the role — listing is gated on `status` as well as the role — and a test pins that.
- `frontend/app/seller/page.tsx` — apply, and see the application's status. This is the **entry** to the seller role, not the seller portal; product CRUD, fulfilment and payouts are M5.
- `frontend/app/admin/page.tsx` — the seller-application queue, so approval is no longer an API-only capability.
- **Email and phone verification — Mock-only** (`backend/app/api/verification.py`, `backend/app/core/messaging.py`). An account can prove control of its own email address and of one Bangladeshi phone number. Only the SHA-256 hash of a code is stored; a code is single use, lasts 15 minutes, is replaced by a resend, and is burned after 5 wrong guesses. Wrong, expired and burned codes share one message so a response cannot confirm that a destination is registered. `POST /verification/email/send` takes no address from the body, so it cannot prove control of somebody else's address. Phone numbers are normalised to E.164 and belong to at most one account. Verification is recorded as a fact and is **not** a login gate, so existing accounts are not locked out. **Delivery goes through the messaging adapter, whose only senders print to the console in development and refuse to emit elsewhere — no real provider is wired, so this is Mock-only and not Done.**
- `alembic/versions/0006_verification.py` — `phone`, `email_verified_at` and `phone_verified_at` on `users`, a unique index on `users.phone`, and the `verification_codes` table. Inspect-first, because revisions 0001 and 0003 build from live `Base.metadata`.
- `frontend/app/verification/page.tsx` — send, confirm and change number. It shows no code, because the API never returns one.
- **Optional TOTP two-factor authentication** (`backend/app/api/two_factor.py`, `backend/app/core/totp.py`, `backend/app/core/crypto.py`). Opt-in for seller and admin accounts. `/auth/login` returns a short-lived challenge instead of tokens when a second factor is owed; only `POST /auth/login/2fa` mints a session. The secret is Fernet-encrypted at rest, codes are single use inside their 30-second step, and ten single-use recovery codes are issued at confirmation. `POST /two-factor/admin-reset/{user_id}` is the escape hatch for a lost device.
- `alembic/versions/0005_two_factor.py` — the `two_factor_credentials` table.
- `frontend/app/security/page.tsx` — setup, confirmation, recovery codes, disable and regenerate. `frontend/app/login/page.tsx` now has a second step.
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
- `ErrorState`, `MockBadge`, `MedicalNotice` and the skip link no longer hardcode English; all four read from the dictionary, which closes the last hardcoded-English surface in the shared components.
- The medical notice is rendered by the component from translated copy instead of being handed the server's English-only `safety_notice`. The server's own sentence is still shown, but inside the model card next to the other machine-generated output.
- `/marketplace` now redirects to `/products`. The old page was a stale duplicate of the catalog with no search, no category filter, no wishlist, no i18n and no loading or error state, but an existing route is an existing link, so the file was kept rather than deleted. `TODO(M4)` records that it can be removed once the marketplace module has a landing page distinct from the catalog.
- `frontend/app/scanner/page.tsx` is typed against the real response shape and names the reader that produced the text. `OCR_UNAVAILABLE` is shown as a warning rather than as an empty result that reads like a failed analysis.
- `tests/test_rbac.py` now asserts that every **privileged** route's path parameters have a sample value. Without one, the refusal test would see a 404 from an unmatched route rather than the 403 it expects, so a new parameterised privileged route could be added and the suite would quietly stop testing it.
- Rate limiting now covers both verification steps: `verification_send` (5 per 15 minutes) and `verification_confirm` (10 per 15 minutes), keyed per account rather than per IP, because six digits is a small space.
- An unknown verification channel answers **422, not 404**. `channel` is a value in the body rather than a path segment, and the field's length cap already answered 422 for a long name, so 404 would have made the answer depend on how the channel happened to be spelled.
- `/api/v1/auth/login` now answers `LoginResponse`: either a token pair, or `two_factor_required` plus a challenge token — never both. Clients that only read `access_token` keep working for accounts without a second factor.
- `GET /api/v1/account/export` reports whether a second factor exists, but never the secret or the recovery-code hashes; exporting a credential would turn a data export into a 2FA bypass.
- `frontend/lib/api.ts` rewritten: `credentials: "include"`, an `ApiError` carrying the HTTP status, the CSRF header echoed from the cookie on unsafe methods, and an `apiUpload()` multipart helper. Twelve pages no longer read or write `localStorage`.
- `backend/app/auth.py::get_current_user` takes a `Request` and enforces CSRF for cookie-authenticated unsafe requests. `Bearer` headers still work and take precedence, so the OpenAPI docs and non-browser clients are unaffected.
- `backend/app/db/session.py` — SQLite `PRAGMA foreign_keys` is now enabled per connection, so the `ON DELETE CASCADE` / `SET NULL` declared on 17 user-owned columns actually run.
- `ai/training/train.py` — class-name ordering bug fixed; the training run now reaches `COMPLETED` and writes every artifact.
- `ai/inference/service.py` — model resolution order is ACTIVE registry row → `AI_MODEL_PATH` → dev mock, with `mock: true` reported explicitly.
- `backend/app/db/seed.py` refuses to run outside development; `DEV_SEED_PASSWORD` overrides the sample constant; the password is no longer printed.
- `README.md` rewritten as a product README with an honest per-feature status table. The previous README is preserved in git history and in the backup folder.

### Fixed
- **`/forgot-password` rendered a reset token the API does not return.** The old page read `result.reset_token`; `POST /api/v1/auth/forgot-password` answers `{success, message}` and nothing else. The field does not exist, so nothing extra was shown — but had it existed, printing it would have been both an account-enumeration oracle and a token leak. The page now shows only the generic confirmation.
- **The consent audit row pointed at nothing.** `consent.id` is a column default, so it does not exist until the row is flushed; the audit row was written with a `NULL` `entity_id` and SQLAlchemy warned about a fully-NULL primary key. A row that looks like a record but points at nothing is worse than no row at all, so the consent is flushed before it is audited.
- **Resending a verification code returned 500.** The old row was deleted and the replacement added inside one unit of work, and SQLAlchemy emitted the `INSERT` before the `DELETE`, so the unique constraint on `(user_id, channel, destination)` rejected what was logically a replacement. Every resend failed.
- **Confirming a 2FA setup spent the time step the user then needed.** The replay guard recorded the step during confirmation, so signing in within the same 30-second window was refused a code that had never been used. Confirmation now verifies possession without consuming it.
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
- **`POST /api/v1/marketplace/checkout` returns 500 on a cart item whose product row is gone** (`KeyError` at `backend/app/marketplace/routes.py:67`, reproduced against a throwaway database). `CartItem.product_id` cascades on delete and M1-6 enabled `PRAGMA foreign_keys`, so this cannot arise on a database created after that fix — it is a legacy-data hazard, not a live one. The fix needs a decision about whether to drop the item or refuse the order, so it is M4-3.
- **A PENDING seller applicant cannot read their own application status.** `GET /api/v1/seller/profile` is gated on `SellerUser` while `POST /api/v1/seller/apply` needs only `CurrentUser`, and the role is granted on approval, so the person who has just applied gets a 403. `/seller` shows a warning notice rather than a red error panel. The fix is a route change plus an RBAC contract test update, so it is M5/M1 work.
- `/reviews` is an honest placeholder: reviews are M4-7 and gated on a verified purchase, and there is no review table, no endpoint and no way to prove a purchase. A placeholder that says the feature does not exist was chosen over a fabricated review feed.
- `WorkspaceNav` fetches `/api/v1/auth/me` on every page that mounts it, so a page that also needs the user makes two calls. A shared user context is still owed.
- No browser E2E smoke flow exists. The customer experience is verified by type-check, build, the i18n guard, a frontend-path-to-backend-route cross-check and the backend suite — not by a person using the app. That gap is M10-2.
- `docs/IMPLEMENTATION_STATUS.md` is stale (it lists implemented features under NOT STARTED) and is left untouched per the no-delete rule. Flagged for M11.
- No servable model checkpoint exists; scans return mock results. No real dataset training run has been attempted.
- The rate limiter is in-process and keyed by IP, which is unsafe behind Bangladeshi carrier NAT and wrong for multi-worker deployment.
- `alembic/versions/0001_initial.py` and `0003_marketplace_community.py` build tables from live `Base.metadata` instead of explicit `op.create_table`, so a future model change silently changes what those migrations do. This is no longer hypothetical: `0004_session_devices`, `0005_two_factor` and `0006_verification` all had to be written defensively because of it.
- The frontend has no refresh-on-401 retry; an expired access cookie sends the user to `/login`.
- **Rotating `SECRET_KEY` makes every stored 2FA secret unreadable**, because the encryption key is derived from it. A rotation runbook has to disable 2FA first. Tracked as TODO(M9).
- 2FA shows a setup key rather than a QR code, because `qrcode` is not a dependency. `POST /two-factor/admin-reset/{user_id}` has no admin UI yet.
- **Verification codes are not delivered anywhere.** The only senders that exist print to the console in development and refuse to emit in any other environment, so the feature is usable in development and nowhere else until an M8 provider is wired. A misconfigured deployment fails visibly rather than silently dropping codes, but it still fails.
- `api/password_reset.py` still has its own console sender instead of using `core/messaging.py`, so there are two places deciding how a message leaves the system. Tracked as TODO(M8).
- Phone verification accepts Bangladeshi numbers only. Other countries need a country selector, because guessing one would send a code to a stranger.
- **Seller approval has no KYC.** An admin approves on a business name alone; there is no document upload, no private storage for it and no review checklist. That is M4-1.
- **There is no way to revoke the `SELLER` role** once granted, other than an admin editing the database. Rejecting an application blocks listing but leaves the role in place, so a genuinely removed seller still passes role-gated reads.
- The seller portal does not exist; `/seller` shows the application and its status, and nothing else.

### Security
- Nothing in this release changed the security posture. The two defects above are functional, not exploitable: the `reset_token` field the old page read does not exist, and the checkout `KeyError` is a legacy-data crash rather than an access-control gap.

## [v0.1.0-baseline] — 2026-12-19

### Added
- Imported the existing SkinSense AI 2.0 codebase as the starting baseline: research package (manifests, reports, training scripts, model registry CLI), FastAPI backend with auth/RBAC/consent/scans/catalog/marketplace/community/seller/notifications/weather/scanner routers, SQLAlchemy models with three Alembic revisions, Next.js 15 frontend, and a pytest suite.

[Unreleased]: https://github.com/tushar347/SkinSenseAI/compare/v0.1.0-baseline...HEAD
[v0.1.0-baseline]: https://github.com/tushar347/SkinSenseAI/releases/tag/v0.1.0-baseline
