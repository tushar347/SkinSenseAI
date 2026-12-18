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

The implementation boundary is tracked in [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md). Architecture, database, privacy, and AI notes are in `docs/`.

## Docker

`docker compose up --build` starts PostgreSQL and the backend. Docker is optional; SQLite is the simplest local fallback.

## Future proprietary SkinSense data

Use `manifests/skinsense_proprietary_template.csv` and enforce patient-level splitting plus explicit training consent.
