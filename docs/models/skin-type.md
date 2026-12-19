# Model card — Skin type classifier

**Registry name:** `Skin type classifier`
**Module:** `ai/inference/skin_type.py`, `ai/inference/skin_type_service.py`
**Endpoint:** `POST /api/v1/skin/type`
**Status:** **Mock-only.** The interface, the governance, the abstention rule
and the HTTP surface exist. **No trained artifact exists, and none can be
activated in this repository** — every threshold in `config/eval_gates.yaml` is
`null`, and the gate treats an unset threshold as "not chosen" rather than "no
minimum", so it fails closed.

This card describes what the capability is *designed* to do. Nothing below has
been measured on a model, because there is no model. Every number in the
abstention config is a starting shape, not evidence — see "Calibration" below.

## What it answers

Four classes, and only four:

| Code | Label |
|---|---|
| `OILY` | Oily |
| `DRY` | Dry |
| `COMBINATION` | Combination |
| `NORMAL` | Normal |

### `SENSITIVE` is deliberately excluded

The roadmap line for M3.3 names five classes including sensitive. This
capability answers four, and the exclusion is structural rather than a
convention.

Sensitivity is a **history of reactions** — stinging, redness, flushing after a
product. A photograph shows none of that. If the label were in the output space
a model would eventually assign it, and a user would read "your skin is
sensitive" as something the app saw in their face.

Three places enforce it, and each one alone would be enough:

1. `SkinTypeResult.predicted_class` is a closed `Literal` that does not contain
   `SENSITIVE`, so a response cannot carry it even if a predictor tried.
2. `ANSWERABLE_CODES` is **derived from that `Literal`** (`SkinTypeCode.__args__`)
   rather than written out beside it, so the two cannot drift. The mock's scores
   are built from it, so the mock cannot emit it either.
3. An artifact whose declared classes are not exactly those four is **refused**,
   not reinterpreted. A five-output head trained on the questionnaire vocabulary
   cannot answer four classes, and mapping its `SENSITIVE` logit onto nothing
   would silently renormalise the other four.

`config/skin_type_map.json` keeps all five codes, because the onboarding
questionnaire offers `SENSITIVE` and the labels live in one place. The map is
the questionnaire's vocabulary; the classifier's output space is narrower than
the map on purpose, and the two are checked against each other rather than
assumed to agree.

## Intended use

One photo in, one skin-type estimate out, or a statement that no estimate can be
made. Not a diagnosis, not a screening record, and not a substitute for the
questionnaire.

## Out of scope

- Diagnosing a skin condition.
- Judging a person's skin, its tone or its health.
- Anything about product reactions, allergies or sensitivity.
- Storing a history — see "Data" below.

## Abstention

The roadmap asks for "calibrated confidence and abstention ('not sure — answer
the questionnaire')". Two thresholds, and **both** must be cleared:

| Threshold | Default | What it catches |
|---|---|---|
| `minimum_top_score` | 0.60 | A flat distribution — the model has no opinion. |
| `minimum_margin` | 0.15 | A near-tie between the top two classes. |

A top score alone is not enough: a model 0.42 sure of oily and 0.41 sure of dry
has a high top score and no information. That is what the margin check exists
for.

**With the shipped numbers the margin guard is dormant, and a test pins that.**
For scores that sum to 1 the runner-up is at most `1 - top`, so the margin is at
least `2 * top - 1`; anything clearing the 0.60 floor therefore has a margin of
at least 0.20, already above the 0.15 the guard asks for. The guard becomes the
*deciding* rule only if an owner lowers the floor below `(1 + minimum_margin) /
2`, or if a caller passes scores that do not sum to 1 — which a calibrated
softmax never does. The test asserting the dormancy is expected to fail after
such a recalibration; that failure is the signal that
`test_a_narrow_margin_abstains_even_when_the_top_score_clears_the_floor` has
become the one covering it.

The rule lives in a module-level `_abstains(scores, uncertainty)` rather than
inline in `predict`, because **`predict` cannot reach its own decision in this
repository**: no artifact clears the release gate, so every call returns
`MODEL_UNAVAILABLE` first. Inline, the rule that decides whether a real answer is
allowed to exist would have had no test at all — four numbers nothing exercises.
That gap was found by mutation, not by reading.

When either threshold fails the result is `UNCERTAIN` and `predicted_class` is
**`None`**, not the top code. A withheld class that still travels in the payload
is one `??` away from being rendered, so the frontend's `renderableSkinType`
refuses a class for any status other than `SUCCESS` as well.

`ABSTAIN_MESSAGE` names the questionnaire, because the questionnaire is the
honest route to a skin type: how skin feels a few hours after washing is a
better signal than how it looks.

### Calibration

`SkinTypeUncertainty`'s defaults are **not** evidence. No skin-type model exists
to calibrate them against. They are a starting shape for a future calibration
run. The class docstring says so, and
`tests/test_skin_type.py::test_the_thresholds_are_not_presented_as_a_measurement`
asserts it, because a reader who saw four numbers next to a model name would
reasonably assume somebody measured them.

Temperature scaling is supported (`calibration_metadata.json` beside the
checkpoint, `temperature` key, clamped to ≥ 1e-3). No such file exists.

## The mock

`MockSkinTypePredictor` returns uniform scores over the four answerable codes,
`status: "UNCERTAIN"`, `result_source: "mock"`, `confidence_category: "LOW"`,
and `MOCK_MESSAGE` — which states that no skin-type model has been evaluated
and that the result is not a measurement.

A mock that returned a confident "Oily" would be the one thing that makes this
capability worse than not having it: it would read as a measurement, and
everything downstream — suitability, recommendations, routines — would consume
it as one. Uniform scores rather than no scores, so the confidence and
abstention path is exercised with a realistic shape.

## Governance

Identical to the condition classifier's, and **the same code**: both loaders
read `ai/inference/governance.py`, so the two cannot drift. That module exists
because three call sites each had their own copy of "may this artifact serve?",
and three copies of a rule whose whole job is to refuse is how a rule stops
refusing.

An artifact may serve only when all of the following hold:

1. The checkpoint and its sibling `model_metadata.json` both exist.
2. The metadata parses and is a JSON **object**. (A JSON array used to raise
   `AttributeError` out of `__init__` — a 500 instead of a refusal.)
3. `evaluation_status` is exactly `"EVALUATED"`. An absent key is refused: a
   metadata file that omits it entirely is the one case in which the artifact has
   certainly not been evaluated, and an earlier version read that as though it
   had been.
4. Its metrics clear `config/eval_gates.yaml`.
5. Its declared classes are exactly the four answerable codes.

All of it runs **before `import torch`**, because the API image ships without
torch and a refused artifact must say why it was refused rather than fail with
`No module named 'torch'`. `tests/test_skin_type.py::test_the_governance_checks_run_without_torch`
proves the ordering rather than assuming it.

## Source resolution

`resolve_skin_type_source()` returns `registry`, `mock` or `unavailable`.

- **registry** — an ACTIVE registry row **named `Skin type classifier`**, whose
  files exist, whose class map agrees with `config/skin_type_map.json`, and
  whose metadata passes governance.
- **mock** — development only, and only when `DEV_MOCK_AI` is set.
- **unavailable** — everything else, including *a configured artifact that
  cannot serve*.

Two rules are load-bearing here.

**The registry lookup is scoped to this capability's model name.** The registry
holds more than one capability now. An unscoped `status == "ACTIVE"` query
ordered by `updated_at` returns whichever row was activated most recently, so
activating a skin-type model would have made the *condition* predictor read that
row, compare its five skin-type classes against the six condition classes in
`config/class_map.json`, and resolve to `unavailable`. One capability would have
switched the other off, silently, and only once a real model could be activated
— which is to say, never in this repository, and therefore never in a test.
`tests/test_skin_type_service.py` pins it in both directions with a real
database. `activate_model` already retired only same-named rows, so the registry
was per-name everywhere except in the lookup.

**A refusal must not become a mock answer.** A configured artifact that cannot
serve resolves to `unavailable`. Quietly substituting a development mock would
put a plausible answer behind a broken deployment, which is the failure the
whole governance layer exists to prevent.

**There is no `AI_MODEL_PATH` equivalent.** `AI_MODEL_PATH` points the condition
classifier at an unregistered file. A second such path for a second capability
would be a second, undeclared way to put an artifact into service, and the
registry is the only path that names a model, versions it and audits its
activation.

## Data

**Nothing is persisted.** No row, no image, no audit row.

A skin-type guess is not a screening record, and storing it would create a new
category of personal data with no deletion path, no export path and no retention
policy yet. The account-deletion cascade would take it with the user, but
nothing would let the user see or remove one entry on its own.

No audit row either: nothing changed state, and an audit row naming a user
alongside a skin-type inference is health-adjacent data about an identified
person, kept for no requirement.

The cost of not storing is real and is stated rather than hidden: **a user cannot
look back at a past answer.** That is why this is a decision rather than an
omission. M3.10 (progress tracking) is where a stored history belongs, and it
should be designed once, with its retention rule, rather than accumulated here.
`tests/test_skin_type_endpoint.py::test_there_is_no_read_endpoint_for_past_classifications`
asserts the route table has not grown a `GET` beside the `POST` without that
decision being revisited.

## Fairness

Nothing to report. No model exists, so there is no per-skin-tone or per-lighting
breakdown to publish.

The gate already requires `min_per_skin_tone_macro_f1` and
`min_per_lighting_macro_f1` to be chosen before anything can be activated, and
an empty group breakdown is refused. A skin-type model whose accuracy tracked how
a person's skin photographs would be exactly the failure the M3.5 fairness work
exists to catch, and the gate is where that gets caught.

## Testing

| File | What it pins |
|---|---|
| `tests/test_skin_type.py` (33) | The label space, the mock, the loader's refusals, the class-list refusal, the abstention rule as a function, and — through a stubbed model — the `SUCCESS` / `UNCERTAIN` / `PROCESSING_ERROR` branches `predict` cannot reach here |
| `tests/test_skin_type_service.py` (12) | Name-scoped registry lookup in both directions, no mock fallback, the development/production defaults, the absence of an env-var path, the cache |
| `tests/test_skin_type_endpoint.py` (23) | RBAC, consent, the rate-limit bucket, validation, error paths, quality rejection as a 200, `result_source`, nothing persisted, and the response schema's closed sets |
| `frontend/scripts/test-api.mjs` (10 cases) | `skinTypeLineKey`, `renderableSkinType` and the badge-length bound — the branches a page's JSX cannot be tested for |

`SkinTypeResult` and `SkinTypeResponse` are **two objects** and the route copies
fields through, so both are closed and both are tested. A closed domain model
with an open API schema is a guarantee that holds only until someone widens the
schema.

## What would make this real

1. A consented, licensed dataset with the four labels, split by **person**.
2. A training run producing a checkpoint and a `model_metadata.json`.
3. An evaluation report with per-class precision/recall/F1, a confusion matrix,
   ECE, an abstention rate, and per-skin-tone and per-lighting breakdowns.
4. **The owner chooses thresholds in `config/eval_gates.yaml`.** Until then
   nothing can be activated, which is the intended state.
5. A calibration run to replace the four placeholder abstention numbers with
   measured ones.
