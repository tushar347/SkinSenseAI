# SkinSense AI

**AI skin analysis, personalized routines and an open skincare marketplace — built for Bangladesh.**

> ⚠️ **SkinSense is not a medical diagnosis product.** Every skin result shows a
> "not a medical diagnosis" notice. Screening results may be uncertain or
> unavailable and must never replace evaluation by a qualified professional.

---

## Vision

Most skincare advice is written for skin types and climates that do not match
Bangladesh: high humidity, strong UV, monsoon swings, and skin tones that public
dermatology datasets under-represent. SkinSense aims to give people here a calm,
honest way to understand their own skin, build a routine that fits their climate
and budget, check products before buying them, and buy from local sellers — while
being explicit about uncertainty instead of pretending to be a doctor.

## Feature status

Status vocabulary: **Done** = implemented and verified by a test or command in this repo ·
**In progress** = partially implemented · **Mock-only** = works only against a mock adapter ·
**Planned** = not started.

| Feature | Status | Evidence / note |
|---|---|---|
| Auth: register, login, refresh rotation, logout, current user | In progress | `tests/test_core_api.py` |
| Email and phone verification | Mock-only | `backend/app/api/verification.py`, `tests/test_verification.py` (43 tests). Hashed single-use codes, per-code attempt counter, E.164 numbers. **Codes are delivered only by the console sender in development** — no real provider is wired, so nothing is actually delivered anywhere else |
| `frontend/app/verification` verification page | Done | Send, confirm, change number. Shows no code, because the API never returns one |
| Optional TOTP 2FA for seller and admin | Done | `backend/app/api/two_factor.py`, `tests/test_two_factor.py` (54 tests), `tests/test_totp.py` (30 tests, RFC 4226/6238 vectors). A password alone never yields tokens for an account with a confirmed factor |
| `frontend/app/security` two-factor setup | Done | Setup, confirmation, recovery codes, disable, regenerate. Shows a setup key, not a QR code |
| `frontend/app/sessions` device list | Done | Static page; the backend routes carry the RBAC and ownership checks |
| httpOnly cookie auth + CSRF protection | Done | `backend/app/api/cookies.py`, `tests/test_cookies.py` (26 tests). `Bearer` headers still accepted |
| Session and device management | Done | `backend/app/api/sessions.py`, `tests/test_sessions.py` (26 tests), `tests/test_signout_everywhere_cookies.py` (14 tests). Revoking a session kills its access tokens immediately. "Sign out everywhere" also sends the cookie-deletion headers — the access cookie is `httpOnly`, so no page can delete it, and without the server's help the browser would keep sending a dead token for 30 more minutes |
| Roles and server-side RBAC | Done | `tests/test_rbac.py` — every privileged route is discovered from the route table and refused for a customer, and the suite fails if a new privileged route's path parameter has no test sample |
| Separate login pages per role | Done | `/login`, `/seller/login`, `/admin/login` share `frontend/components/LoginForm.tsx` and one auth backend. The pages differ only in where they land; the server does not check which door was used |
| Role-aware navigation | Done | `frontend/components/WorkspaceNav.tsx`, `frontend/lib/roles.ts`. Shows links for the roles that can use them. Presentation only — the server still checks every route |
| Shared user context | Done | `frontend/lib/user.tsx` — one `/auth/me` per page load instead of one per component. **Lazy**: nothing is fetched until a component calls `useUser()`, so the seven public pages a signed-out visitor lands on do not each pay for a request that can only answer 401 |
| Refresh-on-401 interceptor | Done | `frontend/lib/api.ts`, `frontend/scripts/test-api.mjs` (32 cases). One refresh in flight shared by every concurrent caller, retry once, then `redirectToLogin()`. Refresh **rotates** — it revokes the presented session and mints a new one — so two concurrent refreshes with the same cookie would leave the browser holding a session that is already revoked, which is why single-flight is a correctness requirement rather than an optimisation. A 401 that means "the password in the body was wrong" is never retried (`NO_REFRESH_PATHS`, 13 paths); retrying `POST /verification/confirm` would also spend a second of only five allowed guesses on a single typo |
| Seller application and admin approval | Done | `backend/app/api/admin.py`, `tests/test_seller_approval.py` (23 tests; mutation-verified). Approval grants the `SELLER` role, which is what actually permits listing products. A PENDING applicant reads their own status from `GET /seller/application`; `GET /seller/profile` stays role-gated. The seller **portal** (product CRUD, fulfilment, payouts) is M5; `/seller` is the entry point that exists today. Note that a listing is created `PENDING_REVIEW` and **no admin approve-product endpoint exists**, so no listing can leave that state |
| Audit logging for sensitive actions | Partial | `backend/app/api/audit.py`, `tests/test_audit.py`, `tests/test_audit_actions.py`. Credential-shaped keys are redacted before the row is written. 17 actions are recorded: login, consent change, scan delete, seller approve/reject, the 2FA events, contact verification, session revocation, account deletion and model registration/activation/retirement. A **failed** login is logged, not audited — an audit row would make that path slower than the unknown-email one and undo the timing equalisation. **Nothing that moves money is audited**: there is no `record_audit` call anywhere in `backend/app/marketplace/`, `backend/app/seller/` or `backend/app/community/`, so order creation, payment and listing creation leave no row. M5/M6 require this |
| Account deletion and data export | Done | `backend/app/api/privacy.py`, `tests/test_privacy.py`. Deletion is a hard delete and requires the current password |
| Per-purpose consent (scan, image history, research training) | In progress | `tests/test_core_api.py`, `tests/test_foundation.py`; image-history consent is enforced |
| Skin scan with quality gate and persistence | In progress | `tests/test_core_api.py`, `tests/test_quality.py` (26), `tests/test_capture_gate_persistence.py` (6), `tests/test_migration_0007.py` (6). Returns **mock** results today |
| Capture quality gate (M3.1) and not-skin / OOD rejection (M3.2) | Done | `ai/inference/quality.py` measures resolution, sharpness, lighting, clipping and flatness, and **every threshold was chosen by measuring it against the 10,079 real SkinDisNet images**, not by picking a round number. The old gate could never fire: `blur_score` measured a `FIND_EDGES` histogram against a threshold of 8.0, a flat grey 512×512 scored 127.75 and the minimum across real photos was 71.1 — because Pillow's `Kernel` filter leaves the outermost pixel ring unfiltered, so a perfectly flat image comes back with a ring of 128 around a field of 0. `sharpness` is now a Laplacian variance with that ring cropped, computed on a copy reduced to 256 px so a threshold means the same thing for a 4000×3000 phone photo and a 512×512 dataset crop. `flatness` rejects screenshots, documents and blank frames (real data maxes at 0.668, a screenshot measures 0.997). **Face detection, occlusion and angle are deliberately not built**: SkinDisNet is body-skin close-ups, a frontal Haar cascade fires on 2.0% of a 400-image sample with every hit a false positive on skin texture, and a detector is the near neighbour of the capability the product principle forbids outright. **A skin-colour floor is measured and refused**: a Chai–Ngan YCbCr box at a 5% floor rejects 11.4% of the real dataset, and the rejection rate by luminance quartile is 17/13/24/37, so the brightest quartile is rejected at more than twice the rate of the darkest — a gate whose rejection rate tracks how a person's skin photographs is not a quality gate. `skin_fraction` is stored and gates nothing. `MIN_SHARPNESS = 3.0` rejects **0.5% of real photos**, stated rather than hidden. Mutation-verified 41 mutations, 0 survivors |
| Capture-gate fix hints (English + Bangla) | Done | `frontend/lib/captureHints.ts` maps each of the six issue codes to one instruction; the report page used to print `IMAGE_BLURRY, NOT_A_PHOTO` at the reader. The key type is **derived from `en.json`** rather than written out, because these keys reach `t()` through a function and the i18n guard only sees literal calls — so a dictionary rename is a compile error instead of a raw key printed on the page. An unrecognised code falls back to a generic retake, never to a specific hint that would describe something nobody measured. `frontend/scripts/test-api.mjs` (10 cases) |
| A scan that no model answered is never shown as a model result | Done | `result_source` (`model`/`mock`/`none`) on every scan read, derived from the stored status rather than a new column so the two cannot disagree — `backend/app/api/routes.py::result_source`, `backend/app/api/schemas.py`, `frontend/lib/resultSource.ts`, `tests/test_scan_result_source.py` (9 tests), `frontend/scripts/test-api.mjs` (4 cases). Mutation-verified 14 mutations, 0 survivors. **`mock: false` is not "a real model produced this"**: a quality-rejected or model-unavailable scan carries it too, because no mock was involved — nothing ran. The report page used to print "Approved model result." for every such scan, which in production configuration is every scan |
| Real model inference | Planned | Resolution order is registry → `AI_MODEL_PATH` → dev mock, but no servable checkpoint exists — and the release gate below means none can be put into service |
| Skin type classifier (M3.3) | Mock-only | `ai/inference/skin_type.py`, `ai/inference/skin_type_service.py`, `POST /api/v1/skin/type`, `frontend/app/skin-type/`, model card `docs/models/skin-type.md`; `tests/test_skin_type.py` (33), `tests/test_skin_type_service.py` (12), `tests/test_skin_type_endpoint.py` (23), `frontend/scripts/test-api.mjs` (10 cases). **It answers four classes, not the roadmap's five: `SENSITIVE` is excluded on purpose** — sensitivity is a history of reactions and a photograph shows none of it. The exclusion is structural, not a convention: the code is absent from `SkinTypeResult.predicted_class`'s `Literal`, absent from `ANSWERABLE_CODES` (**derived** from that `Literal`, so the two cannot drift), and an artifact whose classes include it is *refused* rather than reinterpreted — a five-output head cannot answer four classes, and mapping its `SENSITIVE` logit onto nothing would silently renormalise the other four. `config/skin_type_map.json` keeps five codes because the onboarding questionnaire offers `SENSITIVE` and the labels live in one place. **Abstention is the default**: a top-score floor (0.60) *and* a top-two margin (0.15) must both clear, and an abstention withholds `predicted_class` entirely rather than carrying the top code. **Those numbers are not evidence** — no skin-type model exists to calibrate them against, and a test asserts the docstring says so. **Nothing is persisted**: no row, no image, no audit row, because a skin-type guess is not a screening record and storing it would create a category of personal data with no deletion path, no export path and no retention rule. The cost is that a user cannot look back at a past answer, which is why M3.10 is where a stored history belongs. **The registry lookup is scoped to this capability's name** — without that, activating a skin-type model would have made the *condition* predictor resolve to `unavailable`, silently, and only once a real model could be activated, which is to say never here and therefore never in a test |
| Skin concern detector (M3.4) | Mock-only | `ai/inference/concerns.py`, `ai/inference/concerns_service.py`, `POST /api/v1/skin/concerns`, model card `docs/models/concerns.md`; `tests/test_concerns.py` (38), `tests/test_concerns_service.py` (16), `tests/test_concerns_endpoint.py` (26). **The roadmap's "reuse the existing SkinDisNet model where suitable" is not possible, and that was measured rather than assumed**: `manifests/skindisnet_manifest.csv` (13,680 rows, 36 columns) carries six single-label dermatological condition codes and **zero** cosmetic-concern labels in any column, the intersection with the eight concern codes is **empty**, no row's `class_code` contains a separator so "acne and redness both present" is not representable, the classes are diagnoses the product principle forbids emitting, and the licence is CC BY-NC 4.0 with `commercial_training_allowed=0` on all 13,680 rows of a commercial product. So the class mapping is documented as a table in the module docstring and the loader **refuses** an artifact whose classes are the six condition codes rather than reinterpreting them — two independent layers, the registry class map and the artifact's own declared `classes`. **There is no status meaning "no concerns"**: a photo that shows no visible acne does not mean the person has none, so an empty detection is `UNCERTAIN` and the type has no `NONE_DETECTED`/`CLEAR`/`HEALTHY` to return. **Multi-label is decided per label with no margin rule** — with several concerns legitimately present a small gap between two labels is evidence both are there, not ambiguity, and a margin guard would suppress the second of two real findings. **The head is sigmoid, not softmax**, so findings do not weaken each other. **The count is capped at three and ties are broken by code**, so the same scores always produce the same list. **Nothing is persisted**: no row, no image, no audit row. **No frontend page exists** — the endpoint is API-only today, and adding a page is a separate decision with its own loading/empty/error states and i18n keys |
| Skin tone + lighting estimator (M3.5) | Partial — lighting shipped and measured, skin tone refused | `ai/inference/lighting.py`, `ai/inference/lighting_service.py`, `POST /api/v1/skin/lighting`, model card `docs/models/lighting.md`; `tests/test_lighting.py` (36), `tests/test_lighting_endpoint.py` (26). **The only one of the four photo capabilities that answers without a model**: two gain-invariant ratio statistics over the whole frame, so there is no artifact, no registry row, no environment-variable path and — because the measurement itself runs — **no mock**. The response carries no `result_source`, since none of that field's three states exists here. **Skin tone cannot be inferred from a photograph, and three measurements say so**: a one-stop exposure shift changes the ITA band for **75.6%** of real images (133/176); grey-world colour constancy **raises** that to **88.6%** (147/166), so the standard fix increases the rate at which the answer changes; and between-image ITA variation is only **1.40x** within-image variation (sd 9.1 vs 6.5). Training one is closed off by the data: `skin_tone_raw` is **empty on all 13,680 SkinDisNet rows** (10,079 images, zero labels), and DDI (656 rows, tones 12/34/56) is `external_benchmark_only` with `commercial_training_allowed=0` and **no images on disk at all**. So tone is never inferred — `LightingResult` has no field describing the person, `LightingResponse` has no skin-tone field and `extra="forbid"`, and the module source contains no LAB or YCbCr conversion, the last pinned by reading the AST rather than the response. **The statistics had to be ratios**: a global gain is photometrically the same operation as a darker skin tone under the same light, so `luma_mean` reads a tone/exposure change **3.8x** more than a real lighting change and is rejected, while `unevenness` holds at **28.1x** and `tonal_spread` at **14.1x** (320x and 95x against JPEG q72 re-encode). **The band is NOT independent of skin coverage, and the first version of this module got it wrong**: Pearson r = -0.09 looked clean, but a contingency table over 1,195 gate-accepted images gives **chi2 = 185.58 on 6 df**, with `HIGHLY_UNEVEN` ranging 0.013 to 0.279 across coverage quartiles — an **inverted U**, which a linear coefficient cannot see. Restricting both statistics to skin pixels was measured and is worse: gain invariance collapses 28.1x to **2.43x** and the unmeasurable rate climbs 0.070/0.080/0.125/**0.185** across luminance quartiles, which is the M3.2 defect in a new shape. **So the fairness use is refused and `per_lighting` stays empty**: tone-independence is *unverifiable* here — not unverified — because no dataset in this repository has both images and tone labels. **Lighting correction is not built** — every `config/eval_gates.yaml` threshold is `null`. The four cuts are **population quantiles on the gate-accepted population** (1,198 of 1,200), not quality judgements, giving 19.8% / 66.6% / 13.6%; re-running the *shipped* estimator over a fresh sample gave a worst quantile drift of 3.2% and shares of 21.3 / 64.9 / 13.7. **Every message says the band describes the photo, not the person** — `UNEVEN` covers two thirds of the dataset because a close-up under one lamp is rarely evenly lit. **Nothing is persisted**: no row, no image, no audit row. **No frontend page exists**, so the messages are English-only |
| Six-class SkinDisNet training pipeline | In progress | `ai/training/train.py` — a 24-image smoke run reaches `COMPLETED` and writes all artifacts; no real dataset run has been attempted. The `metrics.json` it writes is shaped by `ai/evaluation/report.py`, so `per_skin_tone` and `per_lighting` are **present and empty** rather than absent: SkinDisNet carries no group labels, so an empty breakdown says "not measured" instead of reading as clean |
| Release gate (`config/eval_gates.yaml`) | Done | `ai/evaluation/gate.py`, `tests/test_eval_gate.py` (42), `tests/test_model_activation_gate.py` (32), `tests/test_predictor.py` (13) — 87 tests, mutation-verified 18/18. **Every threshold in the shipped file is `null` and `status` is `PLACEHOLDER_OWNER_MUST_SET`, so no model can be activated in this repository at all.** It fails closed on an unset threshold, an unrecognised threshold key, an unreadable file, a missing metric, a `bool` where a number belongs, and an empty group breakdown. Enforced in three places, not one: `POST /models/{id}/activate` refuses with 409, the predictor's loader refuses to load, and `resolve_model_source` resolves to `unavailable` — so `/health` cannot report `model_loaded` for an artifact whose every scan would answer `MODEL_UNAVAILABLE` |
| Dataset and model registry | In progress | `tests/test_manifest_validation.py`; activation is wired into inference resolution and gated as above |
| Product catalog, ingredients, owned products | In progress | `tests/test_core_api.py` |
| Deterministic routine output | In progress | `/api/v1/routine` and `frontend/app/routine/page.tsx` |
| Product scanner (barcode + OCR) | Mock-only | `OCR_UNAVAILABLE` unless OCR libraries are installed |
| Marketplace cart, checkout, orders | Mock-only | `MockPaymentProvider`; no real gateway. The pages exist and call real endpoints, but no money moves. A cart item whose product is gone makes `POST /checkout` refuse with 409 and name the item rather than dropping it silently |
| Community posts, comments, reports | In progress | Basic routes; moderation tooling is Planned. **There is no moderation write path at all** — no endpoint hides or removes a post and no report is ever closed, while posts default to `PUBLISHED` and are publicly readable. The `community_post` and `community_comment` rate-limit buckets are declared in `LIMITS` and never passed to `rate_limit_check`, so posting is unlimited today. M7 requires reporting, rate limits and a moderation queue *before* posting is enabled |
| Notifications | In progress | Read-only list; no scheduler, no delivery adapters. Nothing creates a `Notification` outside the seed, there is no mark-as-read, and no endpoint writes `NotificationPreference` — so a user cannot opt out of anything |
| Weather tips | Mock-only | Provider always returns "unavailable" |
| AI skincare assistant | Mock-only | `ai/agent/` (guardrails, prompt-injection defence, read-only tools, turn) + `POST /api/v1/agent/ask`; `tests/test_agent_guardrails.py` (87), `tests/test_agent_prompt.py` (23), `tests/test_agent_service.py` (69), `tests/test_agent_api.py` (40) — 219 tests, mutation-verified 36/36, 0 survivors. **Mock-only**: the default provider is `MockAgentProvider`, which says plainly that no language model was called; a real model requires `OLLAMA_ENABLED`. The safety properties are structural, not keyword lists: `ToolRegistry.register` **refuses** a tool that declares `mutates` or `diagnoses`; a scan's `observations` are withheld unless `result_source == "model"` (never, in this repository); a reply that trips a rule is **replaced whole, never edited**; tools are chosen deterministically from the question's words, so a prompt-injected model cannot choose what to read; and every tool result and the question itself go inside a data block whose delimiter the content cannot produce. Tool calls are logged by **shape** (`name`, `ok`, `duration_ms`, `result_chars`, `truncated`, `error`) — never arguments, never results. An audit row is written only for a detected injection attempt, and even then without the question: a row carrying `actor_user_id` and a reason of `bleeding` would be a durable record that a named person described a symptom. **The triage rules are English-only** — `COVERED_LANGUAGES == ("en",)` and a test pins that as a deliberate tripwire, because a Bangla speaker describing a bleeding mole is matched by nothing. `knowledge_search` is registered and reports that no reviewed knowledge base exists rather than being omitted |
| `frontend/app/assistant` assistant page | Planned | No page exists. The endpoint is authenticated and per-account rate-limited (20 / 5 min); a page would need loading, empty and error states plus English and Bangla keys |
| Seller onboarding, KYC, payouts | Planned | Only a minimal seller application exists |
| Admin portal | In progress | Summary + read endpoints; approvals and moderation are Planned |
| Bangla + English UI | Done | `frontend/i18n/{en,bn}.json` — 607 keys in each language. The key type is computed from `en.json`, so a typo in `t()` is a type error, and `frontend/scripts/check-i18n.mjs` fails the build on key or placeholder parity. **The Bangla is machine-translated and has not been reviewed by a human speaker** |
| Design system | Done | `frontend/app/styles.css`, `frontend/components/ui.tsx` — blush pink, lavender and cream tokens, rounded cards, skeletons, empty and error states, mascot placeholder. `prefers-reduced-motion` and `prefers-contrast: more` are honoured and focus rings are visible |
| Customer pages (onboarding, products, cart, checkout, orders, wishlist) | Done | 34 routes build. Every data-driven page renders loading, empty and error states from `frontend/components/ui.tsx` and `frontend/lib/useResource.ts` |
| Skin result shows the not-a-medical-diagnosis notice | Done | Rendered by the `MedicalNotice` component from translated copy, not from the server's English-only `safety_notice`, so it cannot be missing and cannot be untranslated |
| `/reviews` | Planned | An honest placeholder. Reviews are M4-7 and gated on a verified purchase, and there is no review table or endpoint yet |
| Migrations match the models | Partial | `tests/test_migration_parity.py` (8 tests) compares a fresh `alembic upgrade head` against `Base.metadata` — tables, column names, types **including length**, nullability, primary keys, foreign keys including `ondelete`, and uniqueness. It cannot fail for a table built by `0001_initial` or `0003_marketplace_community`, because both call `Base.metadata.create_all` and so run the same code as the models. Three of the six revisions are written defensively because of that; rewriting them is TODO(M9). `tests/test_migration_0007.py` (6 tests) covers what reflection on a **fresh** database cannot: the upgrade a real deployment takes, from a pre-`0007` schema carrying `blur_score` — up, down, up again, twice, and the constraint preservation that SQLite's drop-column table rebuild could silently lose. See `alembic/README` |
| The API image can migrate its own database | Partial | `docker/backend.Dockerfile` copies `alembic.ini` and `alembic/` and its `CMD` runs `alembic upgrade head` before `uvicorn`. `manifests/` is deliberately not copied — only `ai/training/train.py` reads it. The image ships no torch, so a scan answers `MODEL_UNAVAILABLE` with `is_mock: false`; the intended shape is a separate `inference` image (TODO(M3)). **Docker was not available on the build machine, so neither `docker compose config` nor `docker build` was run** — the compose file was validated by parsing it with PyYAML and the image contents verified in a clean virtual environment holding exactly what the image installs |
| Build context excludes checkpoints and datasets | Done | `.dockerignore` — without it `docker build .` sent 1.9 GB to the daemon (985 MB `training_data/`, 418 MB of smoke-run checkpoints, 358 MB `node_modules/`) and `COPY ai ./ai` would have baked those checkpoints into the image. Docker does not read `.gitignore`, and `ai/models/` is matched there by a `models/` pattern with no `.dockerignore` equivalent |
| Container healthcheck detects a dead database | Done | The probe reads the `/api/v1/health/ready` **body**, because that endpoint answers `200` with `{"status": "degraded"}` when the database is unreachable. Verified against a live server: the new probe exits 0 with a migrated database and 1 with a dead one; a probe checking only `status == 200` exited **0** against the dead database |
| Production deployment | Planned | See `docs/DEPLOYMENT.md` — **not production-ready** |

**No feature in this table should be read as complete.** The measured audit lives in
`docs/TRACEABILITY.md` (built in M11).

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2 |
| Data | SQLAlchemy 2.0, Alembic; SQLite by default, PostgreSQL optional |
| Auth | Argon2 password hashing, JWT access tokens, hashed rotating refresh tokens, httpOnly cookies + CSRF, optional TOTP 2FA, mock email/phone verification |
| AI | PyTorch, torchvision, scikit-learn, Pillow |
| Frontend | Next.js 15 (App Router), React 19, TypeScript |
| Ops | Docker, docker-compose |

## Architecture

```mermaid
flowchart TD
    U["Browser"] --> FE["Next.js 15 App Router"]
    FE -->|"httpOnly cookie + X-CSRF-Token"| API["FastAPI modular monolith"]
    API --> AUTH["Auth, RBAC, consent"]
    API --> SCAN["Scan: quality gate → predictor"]
    API --> CAT["Catalog, owned products, routine"]
    API --> MKT["Marketplace, community, seller, notifications"]
    API --> REG["Research + model registry"]
    API --> DB[("PostgreSQL<br/>SQLite fallback")]
    API --> PRIV[("Private image storage<br/>never public")]
    SCAN --> PRED["ai/inference<br/>mock or Torch predictor"]
    MKT --> ADP["Adapters: payments, shipping,<br/>weather, messaging, OCR, LLM<br/>(mock by default)"]
    TRAIN["Training process<br/>ai/training — separate from the web server"] -.->|"artifacts"| PRED
    TRAIN -.->|"registry"| REG
```

Full detail, including the AI pipeline and the adapter table, is in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Folder structure

```
backend/app/          FastAPI app: main.py, auth.py, api/, db/, and feature modules
  api/                routes.py (core), research, admin, model_registry, password_reset
  db/                 models.py (33 tables), base, session, seed
  marketplace/ community/ seller/ notifications/ weather/ scanner/
ai/
  inference/          predictor boundary, quality gate, schemas
  training/           manifest-guarded PyTorch trainer
  llm/                optional explanation layer (unused by the API today)
  registry/           register a trained artifact in model_versions
config/               class_map.json, training_config.json, schema_definition.json
manifests/            audited split manifests (metadata only)
reports/              dataset audit reports
scripts/              validate / materialize / train / import registry
alembic/              migrations
tests/                pytest suite
frontend/             Next.js App Router app + lib/api.ts
docs/                 roadmap, architecture, branching, deployment, security, AI strategy
docker/               backend Dockerfile
```

## Quick start

**Requirements:** Python 3.12 (the stack is installed for 3.12 in this environment),
Node.js 20+, and optionally Docker.

```powershell
# 1. Backend
py -3.12 -m pip install -r requirements.txt
copy .env.example .env        # then edit values locally — never commit .env
py -3.12 -m alembic upgrade head
py -3.12 -m backend.app.db.seed     # development-only accounts + sample catalog
py -3.12 -m uvicorn backend.app.main:app --reload --port 8000

# 2. Frontend (second terminal)
cd frontend
npm install
npm run dev                   # http://localhost:3000

# 3. Tests
py -3.12 -m pytest -q
```

Backend API docs: <http://localhost:8000/docs>. Health: <http://localhost:8000/api/v1/health>.

Docker (optional): `docker compose up --build` — PostgreSQL + backend. See
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for its current limitations.

### Environment variables

Names only; values live in your own `.env`. `.env.example` holds safe placeholders.

`APP_ENV`, `DATABASE_URL`, `SECRET_KEY`, `FRONTEND_URL`, `DEV_MOCK_AI`,
`STORE_SCAN_IMAGES`, `LOCAL_STORAGE_PATH`, `AI_MODEL_PATH`, `AI_MODEL_VERSION`,
`OLLAMA_ENABLED`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `MAX_UPLOAD_BYTES`,
`NEXT_PUBLIC_API_URL`.

### Development accounts

`python -m backend.app.db.seed` creates clearly labeled **development-only**
accounts: `admin@skinsense.local`, `user@skinsense.local`, `seller@skinsense.local`,
`researcher@skinsense.local`. The seed command prints the development password.
**Never use these credentials outside local development.**

## Roadmap

Twelve modules, M0 → M11, in [`docs/ROADMAP.md`](docs/ROADMAP.md). Summary:

| Module | Focus |
|---|---|
| M0 | Foundation: unblock training, real inference, security defaults, logging |
| M1 | Identity, roles, RBAC, verification, 2FA, CSRF, audit, deletion/export |
| M2 | Customer experience: design system, all customer pages, Bangla + English |
| M3 | AI model suite (14 capabilities), each with tests, model card and registry entry |
| M4 | Marketplace: KYC, catalog, order state machine, payments, shipping, ledger |
| M5 | Seller portal |
| M6 | Admin portal |
| M7 | Community |
| M8 | Notifications and weather |
| M9 | Production and deployment |
| M10 | Quality: test coverage, type-check, smoke flows |
| M11 | Completeness audit: traceability, launch blockers |

## Branching

`main` (stable) ← `develop` (integration) ← `feature/<module>-<name>`, `fix/<name>`, `docs/<name>`.
Conventional Commits, small logical commits, `--no-ff` merges into `develop`.
Never force push, never rewrite history, never push to `main` after the baseline.
Full rules: [`docs/BRANCHING.md`](docs/BRANCHING.md).

## Documentation

| Document | Purpose |
|---|---|
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Modules M0–M11 with done-when checklists |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Components, data flow, roles, AI pipeline, adapters |
| [`docs/BRANCHING.md`](docs/BRANCHING.md) | Branch model and commit rules |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Current state, planned topology, pre-deploy gate |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Public-safe security and privacy policy |
| [`docs/AI_DATA_STRATEGY.md`](docs/AI_DATA_STRATEGY.md) | Datasets, model suite, fairness, guardrails |
| [`CHANGELOG.md`](CHANGELOG.md) | Change history |

## Legal

Terms, Privacy, Returns, Seller Agreement and consent texts in this repository are
**placeholders marked "NEEDS LAWYER REVIEW"** and are not legal advice.

## License

All rights reserved (license TBD).

---

## Previous version of this README (preserved verbatim, 2026-12-19)

The original README was replaced with the product README above. Its full text is kept here, and it also remains in git history (`chore: initial project baseline`) and in the backup folder.

````markdown
# SkinSense AI 2.0

SkinSense is a locally runnable, research-oriented skin-awareness MVP. It preserves the existing SkinDisNet and DDI registry work and adds a FastAPI/SQLAlchemy backend, explicit consent, authentication/RBAC, persisted scans, products, owned products, deterministic routine output, registry APIs, and a Next.js shell.

This is not a medical diagnosis application. Screening results may be uncertain or unavailable and should not replace professional evaluation.

## Audited counts

- SkinDisNet originals: **1710**
- SkinDisNet augmented: **11970** (exactly 7 derivatives per original)
- DDI images: **656**

## Baseline split policy

- 70/15/15 stratified at the **original-image group** level.
- Augmented images are used **only when their parent original is in train**.
- Validation and test use original images only.
- Current training manifest: **9565 images** (train originals + their augmentations).
- Validation: **256 originals**.
- Test: **258 originals**.

### Critical limitation

The uploaded SkinDisNet archives do not contain patient identifiers. Therefore this package cannot guarantee a true patient-level split. Obtain patient-to-image mapping from the dataset authors before reporting patient-independent evaluation.

## Dataset separation

- **SkinDisNet**: use for six-class non-commercial research training.
- **DDI**: keep separate as a research benchmark/fairness resource. Do not merge its diagnostic label space into SkinDisNet. Do not redistribute DDI images.

## Preserved research files

- `SkinSense_Data_Registry.xlsx` — human-readable audit workbook
- `skinsense_dataset_registry.db` — SQLite registry
- `manifests/all_samples_manifest.csv` — master manifest
- `manifests/skindisnet_train_manifest.csv`
- `manifests/skindisnet_val_manifest.csv`
- `manifests/skindisnet_test_manifest.csv`
- `manifests/ddi_manifest.csv`
- `config/class_map.json`
- `config/training_config.json`
- `scripts/materialize_skindisnet.py` — builds train/val/test directories locally

Existing manifests, reports, `config/`, registry database, and training scripts are preserved.

## Recommended model role

Use a dedicated CV classifier (e.g. EfficientNet-B0/ResNet50/ConvNeXt-Tiny) for the six-class baseline. A local vision-language model such as Qwen3-VL can be used for qualitative review or explanation experiments, but should not replace the supervised classifier or dermatologist/pathology ground truth.

## Exact duplicate audit

Three augmented file pairs were byte-identical; one copy from each pair is excluded from the baseline training manifest: CD_219_05, CD_233_05, EC_210_05.

## Local Windows setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
alembic upgrade head
python -m backend.app.db.seed
uvicorn backend.app.main:app --reload --port 8000
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. Backend docs are at `http://localhost:8000/docs`.

## Development accounts

Run the seed command to create clearly labeled development-only accounts:

`admin@skinsense.local`, `user@skinsense.local`, `seller@skinsense.local`, and `researcher@skinsense.local`.

The seed command prints the development password. Never use these credentials in production.

## Implemented API areas

- Auth: register, login, refresh rotation, logout, current user
- Profiles: user profile and self-reported skin profile
- Consent: scan processing, image history, and research training are independent records
- Skin scans: quality gate, mock-safe inference status, persistence, and user-scoped history
- Catalog: products, brands, categories, ingredients, aliases
- Owned products and deterministic owned-product-first routine output
- Dataset importer: `python scripts/import_dataset_registry.py --root .`
- Research and admin registry read endpoints with backend RBAC
- Product scanner with optional local barcode/OCR adapters and graceful `OCR_UNAVAILABLE` behavior
- Marketplace cart and explicitly mock checkout, community posts/reports, notifications, seller applications, and local password recovery
- Manifest-guarded training command: `python -m ai.training.train --config config/training_config.json` (uses `data_root` from config; requires materialized raw data)

## Training workflow

1. Use `scripts/materialize_skindisnet.py` to create `training_data/train|val|test/<class>/...`.
2. Install `requirements.txt`.
3. Train a supervised baseline with `scripts/train_skindisnet.py --data training_data --model efficientnet_b0`.
4. Compare ResNet50 and ConvNeXt-Tiny. Report macro-F1, balanced accuracy and per-class recall, not accuracy alone.
5. Keep DDI separate.

Run `python scripts/validate_manifests.py` before experiments. No accuracy is fabricated before a real training run. Qwen3-VL/Ollama remains optional explanation support and is not a classifier or source of labels.

## Verification

```powershell
pytest -q
alembic upgrade head
python scripts/validate_manifests.py
```

The implementation boundary is tracked in [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md), which is organised Done / Partial / Mock-only / Not started and names the gap in each Partial row. Two of its findings are worth repeating here because they are easy to miss in the table above: **nothing that moves money is audited**, and **community posting is enabled while no moderation write path exists**. Architecture, database, privacy, and AI notes are in `docs/`.

## Docker

`docker compose up --build` starts PostgreSQL and the backend, runs
`alembic upgrade head` before serving, and waits for Postgres to accept
connections first — `depends_on` alone only waits for the container to exist,
which would fail the migration on a cold start.

Docker is optional; SQLite is the simplest local fallback. Note that the image
ships **no torch**, so scans answer `MODEL_UNAVAILABLE` unless `DEV_MOCK_AI=true`
is set — and every mock result carries `is_mock=true` so the UI cannot present
it as real. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for the current
limitations, including that this image has not been built on the machine it was
written on.

## Future proprietary SkinSense data

Use `manifests/skinsense_proprietary_template.csv` and enforce patient-level splitting plus explicit training consent.
````
