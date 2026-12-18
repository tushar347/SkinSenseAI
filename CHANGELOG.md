# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not yet use Semantic Versioning for releases; `v0.1.0-baseline`
marks the imported starting codebase, not a shipped product.

## [Unreleased]

### Added
- `docs/ROADMAP.md` — modules M0–M11 with goals, tasks and done-when checklists.
- `docs/BRANCHING.md` — branch model, commit rules, never-commit list.
- `docs/DEPLOYMENT.md` — current state, planned production topology, pre-deploy gate.
- `docs/AI_DATA_STRATEGY.md` — datasets, model suite plan, fairness commitments, guardrails.
- `CHANGELOG.md` — this file.
- Expanded `docs/ARCHITECTURE.md` and `docs/SECURITY.md`; the previous text of both is preserved verbatim at the end of each file and in git history.
- `.gitignore` extended additively for secrets, databases, image folders, model checkpoints, caches, logs, build output, agent working state and backups.

### Changed
- `README.md` rewritten as a product README with an honest per-feature status table. The previous README is preserved in git history and in the backup folder.

### Known issues
- The training script cannot complete a run (ordering bug inside the first epoch); no real model can be served. Tracked as M0.

## [v0.1.0-baseline] — 2026-12-19

### Added
- Imported the existing SkinSense AI 2.0 codebase as the starting baseline: research package (manifests, reports, training scripts, model registry CLI), FastAPI backend with auth/RBAC/consent/scans/catalog/marketplace/community/seller/notifications/weather/scanner routers, SQLAlchemy models with three Alembic revisions, Next.js 15 frontend, and a pytest suite.

[Unreleased]: https://github.com/tushar347/SkinSenseAI/compare/v0.1.0-baseline...HEAD
[v0.1.0-baseline]: https://github.com/tushar347/SkinSenseAI/releases/tag/v0.1.0-baseline
