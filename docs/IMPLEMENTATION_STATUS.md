# Implementation Status

## DONE

- Preserved SkinDisNet/DDI manifests, reports, registry database, and training scripts.
- SQLAlchemy schema and Alembic migrations for users, sessions, profiles, consents, scans, products, owned products, datasets, models, experiments, and audit records.
- Argon2 password hashing, JWT access tokens, refresh-token rotation/revocation, and backend role checks.
- Development seed command with clearly labeled local-only accounts and conservative sample catalog data.
- Registration, login, refresh, logout, current-user, profile, skin-profile, consent, scan persistence, and scan history APIs.
- Deterministic image quality gate and explicitly marked development mock scan behavior.
- Product/ingredient browsing, admin-gated product creation, owned-product isolation, and deterministic routine endpoint.
- Dataset registry importer using existing manifests/reports and protected research/admin read endpoints.
- Backend tests for auth, RBAC, consent, scan persistence, product ownership, and refresh rotation.
- Next.js foundation and production build.
- Class-map-driven mock/Torch predictor boundary with safe model-unavailable behavior.
- Model artifact registration and admin-controlled activation/retirement endpoints.
- Scan report/history UI with confidence category and user-owned deletion.
- Local-first scanner adapters with graceful OCR-unavailable behavior.
- Initial research and admin dashboard pages consuming protected APIs.
- Local-first scanner with optional barcode/PaddleOCR/Tesseract adapters and `OCR_UNAVAILABLE` fallback.
- Marketplace cart, mock checkout, order history, community posts/comments/reports, notifications, seller application/listing, and local password recovery APIs.
- Manifest-guarded PyTorch training command with weighted loss, early stopping, resume/last checkpoints, ECE, plots, and multi-metric artifacts.
- Evaluated-artifact checks, class-map validation, optional temperature calibration loading, structured predicted-class/model fields, and safe active-model inference.
- Optional structured Ollama explanation fallback and manual weather provider.
- Expanded backend tests covering password reset, IDOR deletion, provider behavior, and optional services.

## PARTIAL

- Model inference: Torch loading, evaluated-artifact checks, calibration metadata, and uncertainty thresholds exist; no real checkpoint is active because no materialized raw dataset/training run is present in this repository.
- Scan image retention supports private local storage, but deletion workflows and object-storage adapters remain.
- Frontend has landing, auth, dashboard, profile, upload, report/history, admin, and research foundations; routine/catalog/scanner workflows still need screens.
- Audit log table exists, but event recording is not yet wired to every sensitive action.
- Product ingredient administration and full recommendation reason persistence are not complete.
- Marketplace, community, seller, notification, and recovery frontend pages are initial connected surfaces; richer detail/moderation screens remain.

## NOT STARTED

- Password change/reset and email verification flows.
- Marketplace, seller system, community moderation, notifications, scanner/OCR, weather, subscriptions, and optional Ollama explanation service.
- Full model comparison/evaluation UI and controlled production activation workflow.
- Production secret management, rate limiting, and comprehensive security hardening.
