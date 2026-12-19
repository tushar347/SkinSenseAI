# Roadmap

Modules M0–M11. Each module lists its goal, its tasks, and a **done-when** checklist.
Status vocabulary used throughout this repository:

| Status | Meaning |
|---|---|
| **Done** | Implemented and verified by a test or a command in this repo. |
| **Partial** | Exists but is incomplete or unverified. |
| **Mock-only** | Works only against a mock adapter; no real provider is wired. |
| **Planned** | Not started. Described here so the intent is recorded. |

Nothing in this document should be read as a claim that the product is complete.

---

## M0 — Foundation

**Goal:** make the existing system safe and honest enough to build on. The training
script currently cannot finish a run, no real model can be served, and several
security defaults are unsafe outside local development.

Tasks
- Fix the `class_names` ordering bug in `ai/training/train.py` and audit train/eval for similar ordering bugs.
- Prove a tiny smoke run reaches `COMPLETED` and writes `model_metadata.json` plus a checkpoint.
- Add a test that training preprocessing and inference preprocessing agree (resize, normalization, class order).
- Load a real model when `AI_MODEL_PATH` is valid; otherwise return an explicit `mock: true` flag so the UI can never present a fake result as real.
- Wire model-registry activation into inference.
- Security: refuse the default JWT secret outside dev; stop returning password-reset tokens in responses; rate-limit login/register/reset/scan; enforce `IMAGE_HISTORY_STORAGE` consent before saving images; validate uploads (content sniffing, size limits, safe filenames); make the dev seed password dev-only.
- Structured logging, request IDs, a global error format, health endpoints.
- Frontend: send the auth header from `/skin-check`; add `/routine` and `/about`.

Done when
- [ ] A smoke training run reaches `COMPLETED` and emits `model_metadata.json` + `model.pt`.
- [ ] `pytest` passes, including the new preprocessing-parity test.
- [ ] `/api/v1/skin/scan` returns `mock: true` when no model is configured and a real prediction when one is.
- [ ] Starting the app with `APP_ENV=production` and the default secret fails fast.
- [ ] No endpoint returns a password-reset token when `APP_ENV != development`.
- [ ] `/skin-check`, `/routine` and `/about` all work in the browser.

## M1 — Identity, roles, security

**Goal:** one user table with real role separation and the security controls a
production service needs.

Tasks
- One user table; roles customer, seller, admin (+ optional staff/moderator). Separate login pages (`/login`, `/seller/login`, `/admin/login`) on one auth backend.
- RBAC dependencies/middleware with a test for every protected route.
- Email/phone verification (mock senders), password reset, session/device management.
- Optional 2FA for admin and seller.
- CSRF protection.
- Audit log table wired to sensitive actions.
- Account deletion and data export.

Done when
- [ ] Every protected route has an RBAC test that fails without the role. — **done** (`tests/test_rbac.py`; mutation-verified)
- [ ] One user table, roles customer/seller/admin, separate login pages on one auth backend. — **done** (`frontend/components/LoginForm.tsx` shared by `/login`, `/seller/login`, `/admin/login`; `frontend/components/WorkspaceNav.tsx` for role-aware navigation; `backend/app/api/admin.py` grants the `SELLER` role on approval, `tests/test_seller_approval.py`). The three pages are **one auth backend and three landing pages**: the server does not check which door was used, because the role is already discoverable by anybody who can sign in and a portal check would only add a lockout path. The seller portal itself (product CRUD, fulfilment, payouts) is M5; `/seller` is the entry point that exists today.
- [ ] Sensitive actions (login, consent change, scan delete, role change, model activation) write audit rows. — **done** (`tests/test_audit_actions.py`, mutation-verified). Login success, consent change and scan delete now write rows alongside the model registry, account deletion, session revocation, the 2FA events, contact verification and seller approval. A **failed** login is logged rather than audited on purpose: an audit row costs a database round trip, so recording only the failures of accounts that exist would make that path measurably slower than the unknown-email path and reintroduce the timing difference the dummy-hash equalisation removes.
- [ ] A user can export their data and delete their account, including stored images. — **done** (`tests/test_privacy.py`)
- [ ] CSRF protection. — **done** (`backend/app/api/cookies.py`, `tests/test_cookies.py`; mutation-verified)
- [ ] Session/device management. — **done** (`backend/app/api/sessions.py`, `tests/test_sessions.py`; mutation-verified)
- [ ] Optional 2FA for admin and seller. — **done** (`backend/app/api/two_factor.py`, `tests/test_two_factor.py`; mutation-verified. A password alone never yields tokens for an account with a confirmed factor. No QR code — a setup key is shown instead)
- [ ] Email/phone verification. — **Mock-only** (`backend/app/api/verification.py`, `tests/test_verification.py`; mutation-verified). The codes, the hashing, the single-use and attempt rules and the audit rows are real and tested. **Delivery is not**: the only senders that exist print to the console in development and refuse to emit elsewhere, so nothing is delivered until an M8 provider is wired. It is deliberately not a login gate, so existing accounts are unaffected.

## M2 — Customer experience

**Goal:** the customer-facing product, in Bangla and English, with a design system
that is clean, friendly and accessible.

Tasks
- Design system: blush pink, lavender, cream; rounded cards; soft shadows; micro-animations; assistant mascot placeholder; skeleton loaders; empty/error states; accessibility basics; mobile-first.
- Pages: onboarding, scan, result, routine, product browse/detail, cart, checkout, orders + tracking, wishlist, reviews, profile, notifications, community.
- i18n via JSON dictionaries (en + bn). Machine-translated Bangla strings carry a comment marking them for human review.

Done when
- [x] Every listed page renders with a loading state, an empty state and an error state. Verified by `npx tsc --noEmit` (exit 0) and `npx next build` (exit 0, 34 routes); the states come from `frontend/components/ui.tsx` and `frontend/lib/useResource.ts`, so a page cannot omit one.
- [x] Language toggle switches all visible strings; untranslated keys are impossible to ship silently. `frontend/scripts/check-i18n.mjs` runs on `prebuild` and fails on key parity, empty values, placeholder parity, unknown `t()` keys or excess depth — 567 keys in both languages, 586 `t()` calls verified. **The Bangla is machine-translated and still needs human review.**
- [x] Every skin result shows a "not a medical diagnosis" notice. Rendered by the `MedicalNotice` component from translated copy rather than from the server's English-only string, so it cannot be absent and cannot be untranslated.
- [ ] A person has used the app in a browser. Nothing in M2 is verified by an end-to-end flow; that is M10-2.

## M3 — AI model suite

**Goal:** each capability is a service module with an interface, loader,
preprocessing, inference, calibration, tests, a model card in `docs/models/<name>.md`,
a registry entry, and a mock fallback that is flagged in the API response.

- **M3.1** Capture quality gate — **shipped, with two lines of this item deliberately not built.** `ai/inference/quality.py` measures resolution, sharpness, lighting, clipping and flatness, and every threshold was chosen by measuring it against the 10,079 real SkinDisNet images rather than by picking a round number. Fix hints are English and Bangla and live in `frontend/lib/captureHints.ts`. **Not built, for measured reasons:** (a) **"single face present"** — the training data is body-skin close-ups (arms, hands, nails, torso), and a frontal Haar cascade fires on 2.0% of a 400-image sample, every hit a false positive on skin texture; a "a face must be present" rule would reject ~98% of the distribution the model was trained on, which is a product change rather than a quality gate, and a detector is the near neighbour of the capability this item forbids outright. The absence is pinned by a test that reads the module source. (b) **Occlusion and angle** — both need facial landmarks, the same dependency the face gate would need; reporting a number that is really a guess would be worse than reporting nothing. **The old gate could never fire:** `blur_score` was the second moment of a `FIND_EDGES` histogram against a threshold of 8.0, and a flat grey 512×512 scored 127.75 while the minimum across real photos was 71.1. The cause was Pillow's `Kernel` filter leaving the outermost pixel ring unfiltered; `sharpness` is now a Laplacian variance with that ring cropped. `MIN_SHARPNESS = 3.0` rejects **0.5% of real photos** — a real cost, stated rather than hidden.
- **M3.2** Not-skin / out-of-distribution rejection — **shipped for the cases that need no learned model.** A screenshot, a document, a chart or a blank frame is built from a handful of flat fills, so `flatness` (the share of the image covered by its eight most common colours) separates them cleanly: the real data maxes at 0.668 and a screenshot measures 0.997, leaving 0.32 of headroom — the widest margin in the gate. **Non-face is not built**, for the M3.1 reason. **Heavy filters are not built**: a filtered photo is a real photograph with altered statistics, and no classical signal separates it from an unfiltered one at an honest threshold. **A skin-colour floor is deliberately not built, and the reason is measured rather than assumed**: a Chai–Ngan YCbCr box at a 5% floor rejects 11.4% of the real dataset, and the rejection rate by luminance quartile is 17/13/24/37 — the brightest quartile at more than twice the rate of the darkest. A gate whose rejection rate tracks how a person's skin photographs is not a quality gate. `skin_fraction` is measured, stored and reported, and gates nothing; a test builds a perfectly textured image entirely outside the skin box and asserts it is still accepted.
- **M3.3** Skin type classifier — **Mock-only, shipped**: `ai/inference/skin_type.py`, `ai/inference/skin_type_service.py`, `POST /api/v1/skin/type`, `frontend/app/skin-type/`, model card `docs/models/skin-type.md`. **It answers four classes, not the five this line names: `SENSITIVE` is excluded on purpose** — sensitivity is a history of reactions and a photograph shows none of it, so a model would eventually assign it and a user would read it as something the app saw in their face. The exclusion is structural: absent from `SkinTypeResult.predicted_class`'s `Literal`, absent from `ANSWERABLE_CODES` (derived from that `Literal`, so the two cannot drift), and an artifact whose classes include it is *refused* rather than reinterpreted — a five-output head cannot answer four classes and mapping its `SENSITIVE` logit onto nothing would silently renormalise the other four. `config/skin_type_map.json` keeps five codes because the onboarding questionnaire offers `SENSITIVE` and the labels live in one place. **Abstention is the default, not the fallback:** both a top-score floor (0.60) and a top-two margin (0.15) must clear, and an abstention withholds `predicted_class` entirely rather than carrying the top code. **Those numbers are not evidence** — no skin-type model exists to calibrate them against, and a test asserts the docstring says so. **Nothing is persisted** — no row, no image, no audit row — because a skin-type guess is not a screening record and storing it would create a category of personal data with no deletion path, no export path and no retention rule; the cost is that a user cannot look back at a past answer, which is why M3.10 is where a stored history belongs. **The registry lookup is scoped to this capability's name**, without which activating a skin-type model would have made the *condition* predictor resolve to `unavailable` — one capability silently switching the other off, and only once a real model could be activated, which is to say never here and therefore never in a test. **A refusal never falls back to the mock.** **There is no `AI_MODEL_PATH` equivalent** for a second capability.
- **M3.4** Skin concern detector, multi-label — **Mock-only, shipped**: `ai/inference/concerns.py`, `ai/inference/concerns_service.py`, `POST /api/v1/skin/concerns`, model card `docs/models/concerns.md`. **"Reuse the existing SkinDisNet model where suitable" is not possible, and that was measured rather than assumed.** `manifests/skindisnet_manifest.csv` (13,680 rows, 36 columns) carries six single-label dermatological condition codes and **zero** cosmetic-concern labels in any column; the intersection between those six and the eight concern codes is **empty**; no row's `class_code` contains a separator of any kind, so the dataset cannot represent "acne and redness both present" at all; the classes are diagnoses the product principle forbids emitting, so renaming `EC` to `TEXTURE` would be a claim that an eczema photograph is an uneven-texture photograph rather than a mapping; and the licence is CC BY-NC 4.0 with `commercial_training_allowed=0` on all 13,680 rows of a commercial product. The class mapping is documented as a table in the module docstring and **the loader refuses an artifact whose classes are the six condition codes rather than reinterpreting them** — two independent layers, the registry row's class map against `config/concern_map.json` and the artifact's own declared `classes` against `ANSWERABLE_CODES`. Two further measured facts constrain later items: `patient_id` and `session_id` are empty on every row, so a person-level split cannot be claimed, and `skin_tone_raw` is empty on all 13,680, so per-skin-tone fairness data cannot come from SkinDisNet — the only dataset here with tone labels is DDI (656 rows, tones 12/34/56), which is `external_benchmark_only` with no images on disk. **There is no status meaning "no concerns"**: a photograph that shows no visible acne does not mean the person has none, so an empty detection is `UNCERTAIN` with a message saying the photo did not support a confident answer *either way*, and the type has no `NONE_DETECTED`/`CLEAR`/`HEALTHY` to return — the API schema repeats the closure rather than inheriting it. **Multi-label is a different decision from multi-class, and the difference is the margin rule:** with several concerns legitimately present at once a small gap between two labels is evidence that both are there, not evidence of ambiguity, so each label is decided alone against its own floor (0.50) and **there is deliberately no margin threshold** — applying the skin-type margin guard here would suppress the second of two real findings. **The head is sigmoid, not softmax**, so the eight concerns do not compete for one unit of probability and a photo with acne and visible pores does not report each as weaker because the other exists. The emitted count is capped (3) and ties are broken by code rather than by dict order, so the same scores always produce the same list. **The four threshold numbers are not evidence** — no concern model exists to calibrate them against, and a test asserts the docstring says so. **Nothing is persisted**: no row, no image, no audit row, for the same reason the skin-type endpoint persists nothing; the cost is that a user cannot look back at a past answer, which is why M3.10 is where a stored history belongs. **The registry lookup is scoped to this capability's name**, and with three capabilities in the registry the isolation is now tested in both directions with a real database. **A refusal never falls back to the mock.** **There is no `AI_MODEL_PATH` equivalent.** **No frontend page exists** — the endpoint is API-only, and a page would need loading, empty and error states plus English and Bangla keys.
- **M3.5** Skin tone + lighting estimator — **the lighting half is shipped and measured; the skin-tone half and the fairness use are refused, for measured reasons.** `ai/inference/lighting.py`, `ai/inference/lighting_service.py`, `POST /api/v1/skin/lighting`, model card `docs/models/lighting.md`. **It is the only one of the four photo capabilities that answers without a model**: two gain-invariant ratio statistics over the whole frame, so there is no artifact, no registry row, no environment-variable path and — because the measurement itself runs — **no mock**, since a mock would replace a real answer with a fake one. The response carries no `result_source` for the same reason: none of that field's three states exists here. **Skin tone cannot be inferred from a photograph, and three independent measurements say so**: a one-stop exposure shift changes the ITA band for **75.6%** of real images (133/176); grey-world colour constancy **raises** that to **88.6%** (147/166), so the standard fix increases the rate at which the answer changes; and between-image ITA variation is only **1.40x** within-image variation (sd 9.1 vs 6.5), while a one-stop shift is 1.5x the within-image sd. Training one is closed off by the data: `skin_tone_raw` is **empty on all 13,680 SkinDisNet rows** (10,079 images, zero labels) and DDI (656 rows, tones 12/34/56) is `external_benchmark_only` with `commercial_training_allowed=0`, `include_in_evaluation=0`, a "Do not redistribute" policy and **no images on disk at all**. So tone is never inferred: `LightingResult` has no field describing the person, `LightingResponse` has no skin-tone field and `extra="forbid"`, and the module source contains no LAB or YCbCr conversion — all three pinned by tests, the last by reading the AST rather than the response, because a test asserting "the response carries no tone" would still pass if an estimator were added and used somewhere else. **The statistics had to be ratios, and that was measured rather than assumed**: a global multiplicative gain is photometrically the same operation as a darker skin tone under the same light, so over 300 real images `luma_mean` reads a tone/exposure change **3.8x** more than a real lighting change and is rejected, while `unevenness` holds at **28.1x** and `tonal_spread` at **14.1x** (320x and 95x against JPEG q72 re-encode). **The band is NOT independent of skin coverage, and the first version of this module got it wrong**: Pearson r = -0.09 looked clean, but a contingency table over 1,195 gate-accepted images gives **chi2 = 185.58 on 6 df** with `HIGHLY_UNEVEN` ranging 0.013 to 0.279 across coverage quartiles — the relationship is an **inverted U**, which a linear coefficient cannot see. **Restricting both statistics to skin pixels was measured and is worse**: gain invariance collapses 28.1x to **2.43x**, and the unmeasurable rate climbs 0.070/0.080/0.125/**0.185** across luminance quartiles, which is the M3.2 defect in a new shape — a measurement that fails more often on brighter photographs fails more often on some people's skin. The whole frame is shipped because the masked variant trades one defect for two worse ones, **not because the whole frame is clean**. **The fairness use is therefore refused and `per_lighting` stays empty**: a grouping variable needs tone-independence, which is *unverifiable* here — not unverified — because no dataset in this repository has both images and tone labels; grouping by it would build a `per_lighting` breakdown that is a skin-tone breakdown wearing a different label, which is the defect M3.5 exists to catch. **Lighting correction is not built** — every `config/eval_gates.yaml` threshold is `null`, so nothing can serve. The four cuts are **population quantiles on the gate-accepted population** (1,198 of 1,200), not quality judgements, giving 19.8% / 66.6% / 13.6% with a smallest group of 163; re-running the *shipped* estimator over a fresh sample gave a worst quantile drift of 3.2% and shares of 21.3 / 64.9 / 13.7, so the thresholds describe a statistic that is actually computed. **Every message says the band describes the photo and not the person** — `UNEVEN` covers two thirds of the dataset because a close-up under one lamp is rarely evenly lit, and a message calling that "poorly lit" would turn a population quantile into a criticism of the reader's photography. **Nothing is persisted**: no row, no image, no audit row, for the same reason the skin-type and concern endpoints persist nothing; the cost is that a user cannot look back, which is why M3.10 is where a stored history belongs. **No frontend page exists** — the endpoint is API-only, and the messages are consequently English-only.
- **M3.6** Ingredient OCR + parser (image → text → normalized INCI list) behind an OCR adapter (mock + real). Ingredient knowledge base with function, irritancy, comedogenicity, conflicts, pregnancy/sensitivity flags, each with source and confidence fields.
- **M3.7** Product suitability engine: Good / Okay / Avoid with explanations (skin type, concerns, sensitivities, allergies, climate).
- **M3.8** Recommendation engine: hybrid rules + content similarity, budget filter, Bangladesh availability, seller rating, diversity.
- **M3.9** Routine engine: AM/PM steps, layering order, ingredient conflict checks, weekly schedule; adapts to feedback and progress.
- **M3.10** Progress tracking: compare scans over time using the same quality gate; trend charts; no medical claims.
- **M3.11** AI agent — **Mock-only, shipped**: `ai/agent/` + `POST /api/v1/agent/ask`, 219 tests, mutation-verified 36/36. LLM adapter (mock default, real only with `OLLAMA_ENABLED`); guardrails (no diagnosis, danger-sign escalation); prompt-injection defences (tool outputs and user text are data, not instructions); per-account rate limits; full tool-call logging by shape. Tools: `skin_profile`, `routine`, `owned_products`, `ingredient_info`, `recent_scans`, `knowledge_search` — read-only, and `ToolRegistry.register` refuses any tool declaring `mutates` or `diagnoses`. **Deviations from this roadmap line, each deliberate:** (a) the tool set is the six the strategy names rather than the six this line names, because `search_products` would duplicate `/products` and `get_weather_tip` / `track_progress` need M3.12 and M3.10; (b) **RAG is not built** — `docs/knowledge/` does not exist and writing unreviewed skincare copy to fill it would be medical-adjacent text a model would cite as though a person had checked it, so `knowledge_search` is registered and reports the absence instead; (c) the triage rules are **English-only**, pinned as an executable tripwire.
- **M3.12** Weather → skincare tip engine (rules + mock weather), run by the daily scheduler.
- **M3.13** Community safety: toxicity/spam filter (rules + adapter); fake-review and counterfeit-listing heuristics feeding the admin moderation queue.
- **M3.14** Data + training pipeline — **tooling only; no dataset downloads; smoke-train only**:
  - dataset registry (source, license, consent status, class counts, per-skin-tone counts) that rejects records lacking consent or license information;
  - consented, revocable, deletable in-app data contribution flow, and an admin labeling queue for expert review with inter-annotator agreement tracking;
  - splits by **person**, never by image; duplicate/near-duplicate detection across splits;
  - reproducible training (seeds, versioned configs, class weighting, phone-photo augmentation, early stopping, resumable checkpoints);
  - evaluation harness: per-class precision/recall/F1, confusion matrix, calibration (ECE), per-skin-tone and per-lighting breakdowns, abstention rate, a fixed golden set;
  - release gate: a model cannot be activated unless it passes the thresholds in `config/eval_gates.yaml` — **implemented in `ai/evaluation/gate.py`, and every threshold in the shipped file is `null`, so nothing can be activated until the owner chooses numbers**;
  - model registry with versions, model cards, shadow mode, rollback, drift monitoring, retraining job definition.

Done when
- [ ] Every M3 service has an interface, a loader, tests, a model card and a registry entry.
- [ ] Every M3 response that came from a mock is flagged in the payload.
- [ ] No face recognition, identity matching or face-embedding storage exists anywhere in the codebase.
- [x] Activation is blocked unless `config/eval_gates.yaml` passes. `ai/evaluation/gate.py` refuses on an unset threshold, an unrecognised threshold key, a placeholder status, an unreadable file, a missing metric and an empty group breakdown. Enforced at activation (409), in the predictor loader, and in `resolve_model_source` so `/health` cannot claim a refused artifact is serving. `tests/test_eval_gate.py`, `tests/test_model_activation_gate.py`, `tests/test_predictor.py` — 87 tests, mutation-verified 18/18.

## M4 — Marketplace

**Goal:** an open marketplace for Bangladesh with customers, sellers and admin.

Tasks
- Seller onboarding with KYC fields (documents in private storage), admin approval, storefronts.
- Products: variants, stock, images, pricing, categories, ingredient lists, authenticity declaration, approval queue.
- Cart, checkout, orders with a state machine (pending, paid, packed, shipped, delivered, cancelled, returned, refunded), multi-seller order splitting.
- Payment adapter: sandbox/mock for bKash, Nagad, an SSLCommerz-style gateway, and Cash on Delivery; webhook signature verification and idempotency; **never store card data**.
- Shipping adapter (mock courier), delivery zones and fees.
- Commission, seller wallet, payout ledger (double-entry style, immutable records), refunds, returns, disputes.
- Verified-purchase reviews, report-product/report-seller, counterfeit-report flow, search + filters (Postgres full-text first), coupons/promotions.

Done when
- [ ] The order state machine rejects every illegal transition (tested).
- [ ] Ledger entries are immutable and balanced (tested).
- [ ] Payment webhooks are signature-verified and idempotent (tested against the mock provider).

## M5 — Seller portal

**Goal:** sellers can run their shop without touching the database.

Tasks
- Dashboard (sales, orders, stock alerts), product CRUD, order fulfilment, returns handling, payout statements, reviews inbox, store settings, analytics.

Done when
- [ ] Every seller action is reachable in the UI and gated by the seller role server-side.

## M6 — Admin portal

**Goal:** one place to operate the business.

Tasks
- KPI dashboard, user/seller management, seller + product approvals, orders/disputes/refunds, commission settings, category + ingredient management, moderation queue, notification campaigns, AI model registry/activation + labeling queue, audit log viewer, system health.

Done when
- [ ] Every admin action is RBAC-gated and audited.

## M7 — Community

**Goal:** a community that is safe by default.

Tasks
- Profiles, skin-type groups, posts, comments, likes, follows, expert badges, reporting, moderation tools, rate limits, spam/abuse controls. **Sensitive skin data is private by default.**

Done when
- [ ] No skin scan data is visible to another user without an explicit, revocable choice.

## M8 — Notifications and weather

**Goal:** timely, opt-in, location-aware tips.

Tasks
- Weather adapter (mock + real via env): temperature, humidity, UV, AQI, caching.
- Notification preferences, scheduler + background worker, push/email/SMS adapters (mock).
- Product-photo upload endpoint under consent rules.

Done when
- [ ] Notifications respect per-channel preferences and can be turned off entirely.
- [ ] Weather tips degrade to "unavailable" rather than inventing data.

## M9 — Production and deployment

**Goal:** a deployable system, with honest documentation of what is and is not ready.

Tasks
- Dockerfiles (backend, frontend), docker-compose (PostgreSQL, Redis, worker, reverse proxy Nginx/Caddy), healthchecks, dev/staging/prod env templates.
- Storage adapter: local disk in dev, S3-compatible in prod. DB backup/restore scripts, migration process, dev-only seed script.
- Hardening: CORS, security headers, secrets management, rate limits, dependency audit (offline tools). Observability: log format, error-tracking hook, basic metrics.
- Docs: `DEPLOYMENT.md` (step-by-step VPS), `RUNBOOK.md`, API docs, `LAUNCH_CHECKLIST.md`.

Done when
- [ ] `docker compose config` validates and every service has a healthcheck.
- [ ] A fresh database can be migrated and seeded from scratch.

## M10 — Quality

**Goal:** enough automated coverage to change code without fear.

Tasks
- Backend unit + integration tests: auth, RBAC, orders, payments (mock), ledger, consent, AI gates.
- Frontend type-check, lint, and a few E2E smoke flows where feasible.
- Coverage notes recorded in `.claude-context/PROGRESS.md`.

Done when
- [ ] The full backend suite passes.
- [ ] Frontend type-check and build pass.

## M11 — Completeness audit

**Goal:** measure reality, then list what only the owner or a human expert can do.

Run at the end of every session, and fully before any launch.

1. Build `docs/TRACEABILITY.md`: every requirement in `VISION.md` and the master prompt → implementing files, tests, status (Done / Partial / Mock-only / Missing), evidence (test name or command).
2. For each portal (customer, seller, admin) list every page and API route and verify a working path, a loading state, an error state and an RBAC test.
3. Run: full backend tests, frontend type-check + build, migrations on a fresh DB, docker-compose config validation, offline dependency audit, secrets scan.
4. Compute completeness **only** from the table: done / total, with partial and mock-only reported separately.
5. Write `docs/LAUNCH_BLOCKERS.md`: everything only the owner can do (merchant accounts, legal review, regulatory checks for cosmetics and face-photo handling in Bangladesh, courier contracts, real consented datasets and expert labeling, domain/server, brand assets) and everything needing a human expert (dermatologist review of recommendations and escalation rules, security penetration test).

Done when
- [ ] `docs/TRACEABILITY.md` and `docs/LAUNCH_BLOCKERS.md` exist and match the code.
