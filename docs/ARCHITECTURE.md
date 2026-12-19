# Architecture

> Status vocabulary: **Done** (verified by a test or command), **Partial**, **Mock-only** (works only against a mock adapter), **Planned**.
> Nothing here is a claim that the system is complete.

## Components

| Component | Technology | Location | Status |
|---|---|---|---|
| Web API | FastAPI + Uvicorn | `backend/app/` | Partial — core routes exist; hardening is M0 |
| ORM / migrations | SQLAlchemy 2.0 + Alembic | `backend/app/db/`, `alembic/` | Partial — see the migration caveat below |
| Database | SQLite by default, PostgreSQL optional | `skinsense.db`, `docker-compose.yml` | Partial |
| Auth | Argon2 + JWT (HS256) + hashed refresh tokens | `backend/app/auth.py` | Partial — dev-only defaults |
| Frontend | Next.js 15 App Router, React 19, TypeScript | `frontend/` | Partial — several pages are stubs |
| Inference boundary | `BaseSkinPredictor` → mock or Torch | `ai/inference/` | Partial — no servable checkpoint yet |
| Training | PyTorch + torchvision + scikit-learn | `ai/training/train.py` | Partial — blocked by an ordering bug, see M0 |
| Model registry | `model_versions` table + CLI | `ai/registry/register_model.py` | Partial — activation not wired to inference |
| Explanation layer | Deterministic fallback + Ollama adapter | `ai/llm/` | Mock-only — no route calls it |
| Scanner | pyzbar / PaddleOCR / pytesseract, lazily imported | `backend/app/scanner/` | Mock-only by default (`OCR_UNAVAILABLE`) |
| Weather | `ManualWeatherProvider` | `backend/app/weather/` | Mock-only — always returns unavailable |
| Payments | `MockPaymentProvider` | `backend/app/marketplace/payment.py` | Mock-only |
| Dataset registry | CSV manifests + audit reports | `manifests/`, `reports/`, `scripts/` | Done for metadata; images stay outside the DB |

## Data flow

```mermaid
flowchart TD
    subgraph FE["Next.js 15 App Router"]
        P["Customer pages"]
        SP["Seller portal (planned)"]
        AP["Admin portal (partial)"]
        LIB["lib/api.ts — apiRequest()"]
        P & SP & AP --> LIB
    end

    subgraph BE["FastAPI modular monolith"]
        MW["CORS + request ID + error format"]
        R1["routes.py — auth, profile, consent,<br/>scan, catalog, owned products, routine"]
        R2["research / admin / model_registry<br/>(RBAC: RESEARCHER / ADMIN / OWNER)"]
        R3["scanner / marketplace / community /<br/>seller / notifications / weather / password_reset"]
        MW --> R1 & R2 & R3
    end

    subgraph AI["AI boundary"]
        Q["Capture quality gate<br/>(Pillow today; M3.1 expands it)"]
        S["inference.service.build_predictor()"]
        MOCK["MockSkinPredictor<br/>mock: true"]
        TORCH["TorchSkinPredictor<br/>temperature + uncertainty + abstention"]
        S --> MOCK
        S --> TORCH
    end

    subgraph AD["Adapters (mock by default, real only via env)"]
        PAY["Payments: bKash / Nagad / SSLCommerz-style / COD"]
        SHIP["Shipping: courier"]
        WX["Weather: temp, humidity, UV, AQI"]
        MSG["Email / SMS / push"]
        OCR["OCR + barcode"]
        LLM["LLM for the assistant"]
        STORE["Storage: local disk / S3-compatible"]
    end

    DB[("PostgreSQL<br/>(SQLite fallback)")]
    PRIV[("Private image storage<br/>never publicly served")]

    LIB -->|"Bearer JWT"| MW
    R1 -->|"POST /skin/scan"| Q
    Q -->|"accepted"| S
    Q -->|"rejected"| DB
    S --> DB
    R1 -->|"only with IMAGE_HISTORY_STORAGE consent"| PRIV
    R1 & R2 & R3 --> DB
    R3 --> PAY & SHIP & WX & MSG & OCR
    R3 --> LLM
    R1 --> STORE
```

### Scan request path

1. `get_current_user` decodes the bearer JWT, checks `type == "access"`, loads an active user.
2. The server checks for a granted `SCAN_PROCESSING` consent row; 403 otherwise.
3. Content-type allowlist, then a size limit enforced by reading `MAX_UPLOAD_BYTES + 1` bytes.
4. The capture quality gate decodes the image and scores resolution, brightness and sharpness. A rejected image never reaches inference.
5. If accepted, `predict()` runs and returns one of `SUCCESS`, `UNCERTAIN`, `MODEL_UNAVAILABLE`, `PROCESSING_ERROR`.
6. `SkinScan` + `ImageQualityResult` + `SkinPrediction` are written in one transaction. `ScanImage` is written **only** when image retention is both configured and consented.
7. The response carries the safety notice, the model version, an explicit `mock` flag, and a confidence category.

## Roles

| Role | Intended access |
|---|---|
| `USER` → to become `CUSTOMER` | Own profile, consents, scans, owned products, routine, cart, orders, community |
| `SELLER` | Seller portal: own listings, orders, payouts. Listing requires an approved seller record |
| `RESEARCHER` | Dataset and model registry reads |
| `MODERATOR` | Community report queue |
| `ADMIN` / `OWNER` | Admin portal, product creation, model lifecycle, audit log |

Role checks are enforced **server-side** on every protected route. The frontend
only hides UI; it is never the authority.

## AI pipeline

```mermaid
flowchart LR
    A["Raw image upload"] --> B["Capture quality gate<br/>resolution, lighting, sharpness,<br/>occlusion, angle"]
    B -->|"reject"| C["User-friendly fix hints<br/>no inference runs"]
    B -->|"accept"| D["Not-skin / OOD rejection<br/>M3.2"]
    D -->|"reject"| C
    D -->|"accept"| E["Preprocessing<br/>resize + ImageNet normalization"]
    E --> F["Model<br/>skin type / concerns / tone"]
    F --> G["Temperature calibration"]
    G --> H["Uncertainty + abstention<br/>top score, top-2 margin"]
    H -->|"below threshold"| I["UNCERTAIN<br/>ask the questionnaire"]
    H -->|"above threshold"| J["Result + confidence category"]
    J --> K["Safety notice:<br/>not a medical diagnosis"]
    I --> K
```

Training is a **separate process**. The web server never trains. Model artifacts
are registered as `EXPERIMENTAL`, promoted to `CANDIDATE`, then `ACTIVE`, and a
release gate (`config/eval_gates.yaml`, enforced by `ai/evaluation/gate.py`) must
pass before activation. The gate is checked in three places, not one: the
activation endpoint refuses with 409, the predictor's loader refuses to load, and
`resolve_model_source` resolves to `unavailable` — so `/health` cannot report
`model_loaded` for an artifact whose every scan would answer `MODEL_UNAVAILABLE`.
The shipped file's thresholds are all `null` placeholders for the owner, so it
passes nothing.

## Adapters

Every external dependency sits behind an interface with a **mock** implementation
that is the default, and a real implementation activated only by environment
variables. No code path calls a real third-party service unless explicitly
configured.

| Adapter | Interface | Mock default | Real activation |
|---|---|---|---|
| Payments | `BasePaymentProvider` | `MockPaymentProvider` | env-gated, M4 |
| Shipping | planned | mock courier | env-gated, M4 |
| Weather | `BaseWeatherProvider` | `ManualWeatherProvider` (returns unavailable) | env-gated, M8 |
| Email / SMS / push | planned | mock senders | env-gated, M8 |
| OCR / barcode | lazy imports in `scanner/` | `OCR_UNAVAILABLE` | installed libs |
| LLM | `BaseExplanationProvider` | deterministic text | `OLLAMA_*` env, M3.11 |
| Storage | planned | local disk under `storage/private` | S3-compatible, M9 |

## Privacy boundaries

- Face and skin photos are sensitive. Explicit per-purpose consent (`SCAN_PROCESSING`, `IMAGE_HISTORY_STORAGE`, `RESEARCH_TRAINING`), minimal retention, deletion on request, private storage, never public URLs.
- **No face recognition, no identity matching, no face-embedding storage.** Skin analysis only.
- Raw dataset images never enter the application database; the registry stores metadata only.

---

## Previous version of this document (preserved verbatim, 2026-12-19)

The original `docs/ARCHITECTURE.md` was replaced with the expanded document above.
Its full text is kept here so nothing is lost, and it also remains in git history
(`chore: initial project baseline`) and in the backup folder.

```text
# Architecture

Next.js browser
      |
      v
FastAPI modular monolith ---- SQLite fallback or PostgreSQL
      |
      +-- Auth/RBAC and consent
      +-- Profiles, scans, products, routines
      +-- Dataset/model research registry
      +-- private local storage
      +-- quality gate and model provider boundary

The web server does not train models. Training remains a separate process. Ollama is optional and may only explain already structured results.
```
