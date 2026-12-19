# Model card — Skin concern detector

**Registry name:** `Skin concern detector`
**Module:** `ai/inference/concerns.py`, `ai/inference/concerns_service.py`
**Endpoint:** `POST /api/v1/skin/concerns`
**Status:** **Mock-only.** The interface, the governance, the multi-label decision
rule and the HTTP surface exist. **No trained artifact exists, and none can be
activated in this repository** — every threshold in `config/eval_gates.yaml` is
`null`, and the gate treats an unset threshold as "not chosen" rather than "no
minimum", so it fails closed.

This card describes what the capability is *designed* to do. Nothing below has
been measured on a model, because there is no model. Every number in the
uncertainty config is a starting shape, not evidence — see "Calibration" below.

## What it answers

Eight concerns, **multi-label** — one photo may name several at once, or none:

| Code | Label |
|---|---|
| `ACNE` | Acne and breakouts |
| `PIGMENTATION` | Dark spots and pigmentation |
| `REDNESS` | Redness |
| `DARK_CIRCLES` | Dark circles |
| `WRINKLES` | Fine lines |
| `PORES` | Visible pores |
| `TEXTURE` | Uneven texture |
| `DRYNESS` | Dryness and flaking |

These are the onboarding questionnaire's own chips
(`frontend/app/onboarding/page.tsx`), unchanged and in the same order, so a
self-reported concern and a detected one are the same word. They are
**observations about the appearance of skin** — not diagnoses, not judgements.

`config/concern_map.json` is the single place the labels live. The endpoint reads
labels from it rather than building them, so a concern added to the predictor and
not to the map fails loudly instead of shipping a raw uppercase code into a
user-facing string.

### There is no status meaning "no concerns"

This is the rule whose violation would be a claim about somebody's skin rather
than a bug.

A photograph that shows no visible acne does not mean the person has none; it
means *that photograph* did not show any. So:

- `ConcernStatus` is `SUCCESS | UNCERTAIN | MODEL_UNAVAILABLE | PROCESSING_ERROR`.
  There is deliberately no `NONE_DETECTED`, `CLEAR`, `HEALTHY` or `NORMAL`.
- An empty detection is **`UNCERTAIN`**, with `NO_CONCERN_MESSAGE`, which says the
  photo did not support a confident answer *either way*.
- The API schema repeats the closure: `ConcernResponse.status` is its own
  `Literal` of five values (the four above plus `QUALITY_REJECTED`), and none of
  them reads as "clear". A domain-model guarantee is not an API-schema guarantee
  when the route copies fields between two objects.

The two abstention messages are deliberately different facts, because conflating
them would tell a reader the model looked and found nothing:

| Message | What actually happened |
|---|---|
| `ABSTAIN_MESSAGE` | The model had no opinion worth naming. |
| `NO_CONCERN_MESSAGE` | Every label was below its floor — the model had an opinion and it was weak. |

The scores still travel on an abstention, so a reader can see what the model saw
without being handed a label.

## SkinDisNet cannot answer this, and the mapping is documented as a refusal

M3.4 says "Reuse the existing SkinDisNet model where suitable and document the
class mapping." The mapping is below. Documenting it is the whole of what reuse
can mean here.

| SkinDisNet class | What it is | Any of the eight concerns? |
|---|---|---|
| `AD` Atopic Dermatitis | a diagnosed inflammatory condition | no |
| `CD` Contact Dermatitis | a diagnosed inflammatory condition | no |
| `EC` Eczema | a diagnosed inflammatory condition | no |
| `SC` Scabies | a diagnosed infestation | no |
| `SD` Seborrheic Dermatitis | a diagnosed inflammatory condition | no |
| `TC` Tinea Corporis | a diagnosed fungal infection | no |

Measured on `manifests/skindisnet_manifest.csv` (13,680 rows, 36 columns):

- **Zero rows carry a cosmetic-concern label.** No column mentions acne,
  pigmentation, wrinkles, pores, dark circles, texture, dryness or redness, and
  the intersection between the six SkinDisNet codes and the eight concern codes is
  **empty**.
- **SkinDisNet is single-label; this capability is multi-label.** No row's
  `class_code` contains a separator of any kind, so the dataset encodes exactly
  one class per image. A model trained on it produces one distribution over six
  mutually exclusive conditions, and "acne and redness both present" is not a
  thing it can represent.
- **SkinDisNet's classes are diagnoses, and the product principle forbids
  diagnosing.** Renaming `EC` to `TEXTURE` would not be a mapping; it would be a
  claim that an eczema photograph is an uneven-texture photograph — false, and a
  diagnosis hidden behind a cosmetic label.
- **The licence is CC BY-NC 4.0 on every row** — `commercial_training_allowed` is
  `0` for all 13,680. A concern detector trained on it could not ship
  commercially, and this is a commercial product.

So the loader **refuses** an artifact whose classes are not exactly the eight
concern codes, rather than reinterpreting them. Two independent layers refuse it:
the service compares the registry row's class map against
`config/concern_map.json`, and the loader compares the artifact's own declared
`classes` against `ANSWERABLE_CODES`. A change that dropped one leaves the other
tested; a change that dropped both fails
`tests/test_concerns.py::test_an_artifact_whose_classes_are_not_the_eight_concerns_is_refused`.

Two further measured facts, recorded because they constrain M3.5 and M3.14 rather
than this item:

- **No patient IDs.** `patient_id` and `session_id` are empty on every row, and
  the manifest says so in its own notes: "Patient ID not supplied in uploaded
  archive; do not claim patient-level split."
- **No skin-tone labels.** `skin_tone_raw` is empty on all 13,680 SkinDisNet rows.
  The only dataset here with tone labels is `manifests/ddi_manifest.csv` (656
  rows, tones 12/34/56), and it is marked
  `recommended_split: external_benchmark_only` with no images on disk. So
  per-skin-tone fairness data for this capability cannot come from either.

## Intended use

One photo in, the concerns visible in it out — or a statement that none can be
named with confidence. Not a diagnosis, not a screening record, not a judgement
of the person's skin, and not a substitute for the questionnaire.

## Out of scope

- Diagnosing a skin condition, or emitting a condition code under any label.
- Asserting that a person has no concerns, or that their skin is clear or healthy.
- Judging a person's skin, its tone or its health.
- Storing a history — see "Data" below.

## The multi-label decision

**Each label is decided alone against its own floor. There is deliberately no
margin threshold.**

This is the whole difference from the skin-type classifier, and getting it wrong
would suppress real findings. For a single-label problem the top-two margin is
what catches a near-tie, because exactly one class must win. Here several
concerns can legitimately be present at once, so a small gap between two labels
is **evidence that both are present, not evidence of ambiguity**. Acne at 0.55
and redness at 0.54 is the normal state of a face. A margin guard would drop the
second of two real findings.

| Threshold | Default | What it does |
|---|---|---|
| `minimum_label_score` | 0.50 | The per-label floor. A label clears it or it does not. |
| `moderate_top_score` | 0.75 | Confidence band boundary. |
| `high_top_score` | 0.90 | Confidence band boundary. |
| `maximum_concerns` | 3 | Caps how many labels one photo may produce. |

Three properties of the rule are load-bearing, and all three are pinned:

- **Only codes in `ANSWERABLE_CODES` can be emitted.** A score dict carrying an
  unexpected key — a condition code, a typo, a code added on the server and not
  here — is dropped rather than returned, because the closed `Literal` on
  `ConcernResult.concerns` would reject it at construction and the whole answer
  would become a 500 instead of a shorter list.
- **The cap keeps the strongest, not the first few.** A photo just above every
  floor would otherwise return eight labels, and a reader treats a long list as a
  stronger finding than a short one.
- **Ties are broken by code, not by dict order.** Equal scores have no natural
  order, so the code decides; otherwise the same scores could render as two
  different lists and a reader would think something changed.

The rule lives in a module-level `_detected(scores, uncertainty)` rather than
inline in `predict`, for the reason `_abstains` does in the skin-type module:
**`predict` cannot reach its own decision in this repository.** No artifact clears
the release gate, so every call returns `MODEL_UNAVAILABLE` first. Inline, the
rule deciding whether a claim about someone's skin may exist would have had no
test at all.

### The head is sigmoid, not softmax

A multi-label head's outputs are independent per label. A softmax would make the
eight concerns compete for one unit of probability, so a photo with acne and
visible pores would report each as weaker *because the other exists* — which is
the wrong model of a face. `TorchConcernPredictor` builds a `Sigmoid` head, and
`tests/test_concerns.py::test_the_head_is_sigmoid_not_softmax` uses a stub whose
`softmax` raises if it is ever called.

### Calibration

`ConcernUncertainty`'s defaults are **not** evidence. No concern model exists to
calibrate them against. They are a starting shape for a future calibration run.
The class docstring says so, and
`tests/test_concerns.py::test_the_thresholds_are_not_presented_as_a_measurement`
asserts it, because a reader who saw four numbers next to a model name would
reasonably assume somebody measured them.

Temperature scaling is supported (`calibration_metadata.json` beside the
checkpoint, `temperature` key, clamped to ≥ 1e-3). No such file exists.

## The mock

`MockConcernPredictor` returns uniform scores over the eight answerable codes,
`status: "UNCERTAIN"`, `result_source: "mock"`, `confidence_category: "LOW"`, and
`MOCK_MESSAGE` — which states that no concern-detection model has been evaluated
and that the result is not a measurement.

Uniform scores, so the multi-label and abstention paths are exercised with a
realistic shape. And uniform *because eight equal scores cannot clear the 0.50
floor*: the mock cannot produce a detection by accident even if the floor is
retuned downwards, and a test asserts `max(scores) < minimum_label_score`.

A mock that returned a confident "Acne" would be the one thing that makes this
capability worse than not having it: it would read as a measurement, and
everything downstream — suitability, recommendations, routines — would consume it
as one.

## Governance

Identical to the other two capabilities', and **the same code**: all three
loaders read `ai/inference/governance.py`, so they cannot drift. That module
exists because three call sites each had their own copy of "may this artifact
serve?", and three copies of a rule whose whole job is to refuse is how a rule
stops refusing.

An artifact may serve only when all of the following hold:

1. The checkpoint and its sibling `model_metadata.json` both exist.
2. The metadata parses and is a JSON **object**. (A JSON array used to raise
   `AttributeError` out of `__init__` — a 500 instead of a refusal.)
3. `evaluation_status` is exactly `"EVALUATED"`. An absent key is refused.
4. Its metrics clear `config/eval_gates.yaml`.
5. Its declared classes are exactly the eight answerable codes.

All of it runs **before `import torch`**, because the API image ships without
torch and a refused artifact must say why it was refused rather than fail with
`No module named 'torch'`.
`tests/test_concerns.py::test_the_governance_checks_run_without_torch` proves the
ordering rather than assuming it.

## Source resolution

`resolve_concern_source()` returns `registry`, `mock` or `unavailable`.

- **registry** — an ACTIVE registry row **named `Skin concern detector`**, whose
  files exist, whose class map agrees with `config/concern_map.json`, and whose
  metadata passes governance.
- **mock** — development only, and only when `DEV_MOCK_AI` is set.
- **unavailable** — everything else, including *a configured artifact that
  cannot serve*.

Two rules are load-bearing here.

**The registry lookup is scoped to this capability's model name.** The registry
holds three capabilities now. An unscoped `status == "ACTIVE"` query ordered by
`updated_at` returns whichever row was activated most recently, so activating a
concern model would have made the *condition* predictor read that row, compare
eight concern codes against the six condition codes in `config/class_map.json`,
and resolve to `unavailable`. One capability would have switched another off,
silently, and only once a real model could be activated — which is to say, never
in this repository, and therefore never in a test.
`tests/test_concerns_service.py::test_activating_a_concern_model_switches_neither_other_capability_off`
pins it in both directions with a real database, and asserts all three
capabilities resolve. `activate_model` already retired only same-named rows, so
the registry was per-name everywhere except in the lookup.

**A refusal must not become a mock answer.** A configured artifact that cannot
serve resolves to `unavailable`. Quietly substituting a development mock would
put a plausible answer behind a broken deployment, which is the failure the whole
governance layer exists to prevent.

**There is no `AI_MODEL_PATH` equivalent.** `AI_MODEL_PATH` points the condition
classifier at an unregistered file. A third such path for a third capability
would be a third, undeclared way to put an artifact into service, and the
registry is the only path that names a model, versions it and audits its
activation.

## Data

**Nothing is persisted.** No row, no image, no audit row.

A concern list is a new category of personal data about an identified person, and
storing it would create data with no deletion path, no export path and no
retention rule yet. The account-deletion cascade would take it with the user, but
nothing would let the user see or remove one entry on its own.

No audit row either: nothing changed state, and an audit row naming a user
alongside a list of concerns about their skin is health-adjacent data about an
identified person, kept for no requirement.

The cost of not storing is real and is stated rather than hidden: **a user cannot
look back at a past answer.** That is why this is a decision rather than an
omission. M3.10 (progress tracking) is where a stored history belongs, and it
should be designed once, with its retention rule, rather than accumulated here.
`tests/test_concerns_endpoint.py::test_there_is_no_read_endpoint_for_past_concern_checks`
asserts the route table has not grown a `GET` beside the `POST` without that
decision being revisited.

## Access

Authenticated and **not role-gated**: the route reads nothing but the bytes the
caller uploaded and touches no other account, so there is no privileged
capability here for a role to protect. It is declared in
`tests/test_rbac.py::AUTHENTICATED_ROUTES` for exactly that reason, and the
declaration is what makes the next such route a reviewed decision.

`SCAN_PROCESSING` consent is required, because this is processing a photo of the
caller's skin — the same purpose the scan route gates on. Gating one while
leaving the other open would make the consent meaningless.

Its rate-limit bucket is `skin_concerns_detect` (20 per 300s), separate from
`skin_scan` and `skin_type_classify`. A user who has used their scan allowance
must not be refused a concern check for a reason that has nothing to do with it.
It is also the only one of the three that can run a multi-label head, which is a
different cost from a single-label one.

## Fairness

Nothing to report. No model exists, so there is no per-skin-tone or per-lighting
breakdown to publish — and, as measured above, neither SkinDisNet nor DDI could
supply the tone labels this capability would need even if one did.

The gate already requires `min_per_skin_tone_macro_f1` and
`min_per_lighting_macro_f1` to be chosen before anything can be activated, and
an empty group breakdown is refused. A concern model whose detection rate tracked
how a person's skin photographs would be exactly the failure the M3.5 fairness
work exists to catch, and the gate is where that gets caught.

## Testing

| File | What it pins |
|---|---|
| `tests/test_concerns.py` (38) | The label space, the absence of any "no concerns" status, the mock, the loader's refusals, the parametrised SkinDisNet refusal, the multi-label rule as a function, and — through a stubbed model — the `SUCCESS` / `UNCERTAIN` / `PROCESSING_ERROR` branches `predict` cannot reach here, plus the sigmoid-not-softmax head |
| `tests/test_concerns_service.py` (16) | Name-scoped registry lookup across all three capabilities, no mock fallback, the class-map refusal in both layers, the development/production defaults, the absence of an env-var path, the cache, and the unavailable-source branch |
| `tests/test_concerns_endpoint.py` (26) | RBAC, consent, the rate-limit bucket's separation from the other two, validation, error paths, quality rejection as a 200, `result_source`, nothing persisted, the closed response schema, and the absence of a read endpoint |

`ConcernResult` and `ConcernResponse` are **two objects** and the route copies
fields through, so both are closed and both are tested. A closed domain model
with an open API schema is a guarantee that holds only until someone widens the
schema.

## What would make this real

1. A consented, licensed dataset with the eight labels **multi-label** — several
   per image, which rules out every single-label dataset here — split by
   **person**.
2. A training run producing a checkpoint and a `model_metadata.json`, with a
   sigmoid head over eight outputs.
3. An evaluation report with per-label precision/recall/F1, a label co-occurrence
   matrix, ECE, an abstention rate, and per-skin-tone and per-lighting
   breakdowns.
4. **The owner chooses thresholds in `config/eval_gates.yaml`.** Until then
   nothing can be activated, which is the intended state.
5. A calibration run to replace the four placeholder numbers with measured ones,
   and an owner decision on the cap — three labels is a starting shape, not a
   finding.
