# AI and Data Strategy

> Status vocabulary: **Done** (verified by a test or command), **Partial**,
> **Mock-only**, **Planned**. No accuracy, fairness or coverage claim in this
> document should be read as a measurement unless it names the artifact it came from.

## Product principle

SkinSense is a **skin-awareness** product, not a diagnosis product. Every result
carries a "not a medical diagnosis" notice. The model suite exists to give users
better information about their own skin and to help them choose products — never
to diagnose, prescribe, or replace a dermatologist.

Three hard constraints apply to every model and every dataset:

1. **No face recognition, no identity matching, no face-embedding storage.** Skin analysis only.
2. **No label or prediction from a generative model.** A vision-language model may explain an already-structured result; it never produces ground truth and never overrides a classifier status.
3. **Consent and license are prerequisites.** A dataset record without consent or license information is rejected by the registry.

## What exists today

### Datasets (metadata only, images stay outside the application DB)

| Dataset | Role | Counts | License note |
|---|---|---|---|
| SkinDisNet | Six-class non-commercial research training | 1,710 originals + 11,970 augmented = 13,680 registered | CC BY-NC 4.0; non-commercial |
| DDI | External research benchmark and fairness resource, kept **separate** | 656 images, 78 diseases | Do not merge its label space into SkinDisNet; do not redistribute images |

Audited split policy: 70/15/15 stratified at the **original-image group** level.
Augmented images are used only when their parent original is in train; validation
and test use originals only. Current manifests: 9,565 train / 256 val / 258 test.
Three byte-identical augmented pairs are excluded from the baseline training
manifest.

**Critical limitation:** the uploaded SkinDisNet archives contain no patient
identifiers, so a true **patient-level split cannot be guaranteed**. Any reported
evaluation is an image-group-level evaluation, not a patient-independent one. This
must be stated in every evaluation report.

### Six classes

`config/class_map.json`: AD Atopic Dermatitis, CD Contact Dermatitis, EC Eczema,
SC Scabies, SD Seborrheic Dermatitis, TC Tinea Corporis.

### Training

`ai/training/train.py` refuses to start if any augmented sample is outside train
or any image family crosses splits, and refuses if materialized class folders
disagree with `config/class_map.json`. It uses class-weighted cross-entropy,
`ReduceLROnPlateau`, early stopping on validation macro-F1, resumable checkpoints,
and writes metrics, plots, calibration metadata and `model_metadata.json`.

### Inference

`ai/inference/` exposes a `BaseSkinPredictor` boundary with a mock implementation
and a Torch implementation. The Torch loader refuses to load unless the checkpoint
and metadata exist, `evaluation_status` is `EVALUATED`, the metadata classes match
`config/class_map.json`, and the architecture is supported. It applies an optional
temperature and abstains (`UNCERTAIN`) when the top score or top-2 margin is below
threshold.

### Model governance

`ai/registry/register_model.py` inserts a `model_versions` row as `EXPERIMENTAL`.
Admins promote to `CANDIDATE` and `ACTIVE` through the model-registry API, which
writes audit rows. **Activation is not yet wired to inference** — see M0.

## Known gaps (measured, not speculated)

- The training script currently cannot complete a run; it fails inside the first
  epoch on an ordering bug. Every `run_status.json` in `ai/models/` is stuck at
  `EVALUATING`.
- No `model_metadata.json` or `calibration_metadata.json` exists anywhere in the
  repository, and `AI_MODEL_PATH` is blank in `.env.example`. **No real model can
  be served today**; the API returns mock results, flagged in the response.
- The only checkpoints present are four tiny smoke runs. The best `metrics.json`
  among them reports macro-F1 ≈ 0.04 and balanced accuracy ≈ 0.17 — chance level.
  These artifacts must never be activated.
- A second, legacy training path (`scripts/train_skindisnet.py`) produces an
  incompatible artifact format and bypasses every manifest guard.
- The `RESEARCH_TRAINING` consent is stored but not read by any code path.

## Planned model suite (M3)

Each capability becomes a service module with an interface, loader, preprocessing,
inference, calibration, tests, a model card in `docs/models/<name>.md`, a registry
entry, and a mock fallback flagged in the API response.

| # | Capability | Notes |
|---|---|---|
| M3.1 | Capture quality gate | Single face present, blur, lighting, occlusion, angle, resolution; user-friendly fix hints. No recognition. |
| M3.2 | Not-skin / OOD rejection | Non-face, screenshots, heavy filters. |
| M3.3 | Skin type classifier | Oily, dry, combination, normal, sensitive. Calibrated confidence and abstention ("not sure — answer the questionnaire"). |
| M3.4 | Skin concern detector | Multi-label: acne, pigmentation/dark spots, redness, dark circles, wrinkles, pores, texture. Reuse SkinDisNet where suitable; document the class mapping. |
| M3.5 | Skin tone + lighting estimator | Fitzpatrick-style, for fairness evaluation, shade-aware recommendations and lighting correction. Never presented as a judgement of the user. |
| M3.6 | Ingredient OCR + parser | Image → text → normalized INCI list behind an OCR adapter. Knowledge base with function, irritancy, comedogenicity, conflicts, pregnancy/sensitivity flags, each with source and confidence. |
| M3.7 | Product suitability engine | Good / Okay / Avoid with explanations. |
| M3.8 | Recommendation engine | Hybrid rules + content similarity, budget filter, Bangladesh availability, seller rating, diversity. |
| M3.9 | Routine engine | AM/PM steps, layering order, ingredient conflicts, weekly schedule; adapts to feedback and progress. |
| M3.10 | Progress tracking | Same quality gate across scans; trend charts; no medical claims. |
| M3.11 | AI agent | **Mock-only, shipped.** LLM adapter (mock default; real only with `OLLAMA_ENABLED`), six read-only tools, guardrails, escalation triggers, prompt-injection defences, per-account rate limits, full tool-call logging by shape. **RAG is not built**: `docs/knowledge/` does not exist and unreviewed skincare copy will not be written to fill it, so `knowledge_search` reports the absence. Triage rules are English-only. 219 tests, mutation-verified 36/36. |
| M3.12 | Weather → tip engine | Rules + mock weather, run by the daily scheduler. |
| M3.13 | Community safety | Toxicity/spam filter, fake-review and counterfeit heuristics feeding the moderation queue. |
| M3.14 | Data + training pipeline | Tooling only; no downloads; smoke-train only. |

### M3.14 detail

- **Dataset registry** with source, license, consent status, class counts and per-skin-tone counts. Records lacking consent or license information are rejected.
- **Consented contribution flow**: in-app data contribution that is revocable and deletable, plus an admin labeling queue for expert review with inter-annotator agreement tracking.
- **Splits by person, never by image**, with duplicate and near-duplicate detection across splits.
- **Reproducible training**: seeds, versioned configs, class weighting, phone-photo augmentation, early stopping, resumable checkpoints.
- **Evaluation harness**: per-class precision/recall/F1, confusion matrix, calibration (ECE), per-skin-tone and per-lighting breakdowns, abstention rate, and a fixed golden set.
- **Release gate** (`ai/evaluation/gate.py`): a model cannot be activated unless it passes `config/eval_gates.yaml`. Implemented and enforced at three points — `POST /models/{id}/activate`, `TorchSkinPredictor._load`, and `resolve_model_source` — so `/health` cannot report `model_loaded` for an artifact every scan would refuse. **Every threshold in the shipped file is `null` and `status` is `PLACEHOLDER_OWNER_MUST_SET`, so no model can be activated in this repository at all.** A `null` threshold is read as "not chosen", not "no minimum", and fails; an unrecognised threshold key fails; an unreadable or malformed gate file fails. Those thresholds are the owner's to set — this repository does not choose them.
- **Model registry** with versions, model cards, shadow mode, rollback, drift monitoring and a retraining job definition.

## Fairness commitments

- Skin tone and lighting are measured so that performance can be **reported** per group, including for South Asian skin tones, which are underrepresented in most public dermatology datasets.
- A fairness number is only ever reported from the evaluation harness, broken down by skin tone and lighting. No aggregate accuracy is presented as evidence of fairness.
- The DDI dataset is kept separate precisely because it carries skin-tone and malignancy annotations useful for fairness work; its label space is never merged into SkinDisNet.

## Assistant guardrails (M3.11)

- No diagnosis. No prescribing. No overriding a classifier status.
- Escalation to "see a dermatologist" on red-flag language: severe pain, spreading rash, bleeding or changing moles, and similar.
- Tool outputs and user text are treated as **data, not instructions** (prompt-injection defence).
- Per-user rate limits and full tool-call logging.

## What would make this real

The following cannot be produced by code and are tracked in `docs/LAUNCH_BLOCKERS.md`:

- Real consented datasets, with patient-level identifiers, from the target population.
- Expert (dermatologist) labeling and review of recommendation and escalation rules.
- Owner-set evaluation thresholds in `config/eval_gates.yaml`.
- Regulatory review for cosmetics and face-photo handling in Bangladesh.
