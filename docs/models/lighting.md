# Model card — Lighting estimator

**Capability name:** `Lighting estimator`
**Module:** `ai/inference/lighting.py`, `ai/inference/lighting_service.py`
**Endpoint:** `POST /api/v1/skin/lighting`
**Status:** **Done — measured, and the only one of the four photo capabilities
that answers without a model.** Every number below came from measuring the
10,079 real SkinDisNet JPEGs on disk. There is no artifact, no registry row, no
environment-variable path and no mock, and the reasons are recorded rather than
left as an absence.

The roadmap line this implements is **M3.5**: "Skin tone + lighting estimator
(Fitzpatrick-style) for fairness evaluation, shade-aware recommendations and
lighting correction. Never presented as a judgement of the user."

**The lighting half is built. The skin-tone half is refused, and the refusal is
measured rather than asserted.** The fairness use is refused for a separate
reason, also measured. See "Skin tone" and "Fairness" below.

## What it answers

How evenly one photograph is lit. Two numbers and a band:

| Field | Meaning |
|---|---|
| `unevenness` | Spread of the 3×3 block means, divided by the frame mean. |
| `tonal_spread` | `(p95 − p5) / p50` of the luminance histogram. |
| `band` | `EVEN` \| `UNEVEN` \| `HIGHLY_UNEVEN` — a property of **the photograph**. |

Both statistics are **ratios**, and that is the whole design rather than an
implementation detail. See "Gain invariance" below.

The two are not independent evidence. They measure one underlying property from
two directions — spatial and tonal — and correlate at **r = 0.857** on the
1,200-image sample the thresholds were cut at, and at **r = 0.827** when the
*shipped* implementation was re-run over a fresh 1,195-image sample. The two
figures come from different samples and both are reported rather than picking
the larger one. Either way they are two views of one signal, so a band is
decided on both and never treated as two agreeing measurements.

## There is no model, and that is a finding rather than an omission

The other three capabilities in this package resolve an artifact through the
registry, refuse one that cannot serve, and answer `unavailable` rather than
falling back to a mock. **None of that applies here**, and each absence has a
reason:

- **No artifact.** Two statistics are computed from the pixels. Nothing is
  loaded, so nothing can be missing, unreadable or unevaluated.
- **No registry row and no model name.** A capability with no artifact has
  nothing to register, and `activate_model` retiring same-named rows would be
  retiring nothing.
- **No environment-variable path.** There is no artifact to point at. The other
  three have no such path either, for the reason that an undeclared way to put
  an artifact into service is exactly what the registry exists to prevent.
- **No mock.** A mock exists to stand in for a model that cannot serve. The
  measurement itself runs, so a mock would replace a real answer with a fake one
  — the substitution the other three capabilities refuse.
- **No `result_source` in the response.** That field distinguishes a measurement
  from a development mock and from an unavailable model. None of those three
  states exists here, so a `model` value would be a claim that a model produced
  the number.

The service module exists anyway, and deliberately: it is one function that
delegates, plus a docstring recording why the four resolution steps the others
need are absent. It means the endpoint and any future evaluation harness read
one implementation of "estimate lighting", and that a learned lighting model
added later has an obvious place to put its resolution rather than being bolted
onto the route.

## Gain invariance, and why it is the entire design

The confound is one operation. **A global multiplicative gain is photometrically
the same as a darker skin tone under the same light.** No estimator reading
absolute pixel level can tell them apart.

So the test a lighting statistic has to pass is not "does it respond to light"
but "does it respond to light *more than* it responds to tone and exposure".
Measured on 300 real images, three transformations applied to each:

| statistic | Δ under gain 0.6 | Δ under uneven light | uneven/gain | verdict |
|---|---|---|---|---|
| `luma_mean` | 56.23 | 14.35 | **0.26** | reads tone/exposure 3.8× more than light |
| `highlight_fraction` | 0.112 | 0.068 | 0.61 | contaminated |
| `shadow_fraction` | 0.017 | 0.001 | 0.08 | contaminated |
| `clipped_fraction` | 0.100 | 0.098 | 0.98 | cannot separate them |
| **`unevenness`** | 0.0037 | 0.1047 | **28.1** | passes |
| **`tonal_spread`** | 0.0092 | 0.1300 | **14.1** | passes |

Only the last two survive, and both are ratios, which is *why* they survive: a
global gain multiplies numerator and denominator alike. Against benign noise
(JPEG q72 re-encode of the unchanged frame) they hold at **320×** and **95×**.

`luma_mean` is deliberately **not reported**, even as a diagnostic. A number
that tracks how a person's skin photographs does not belong in a payload a
reader might mistake for a fairness-safe measurement.

Two further statistics were measured and dropped as non-discriminators:
whole-frame `a*` (redness) has a validity/reliability ratio of only **6.0×** and
an exposure shift of **0.14×** the between-image sd; `b*` (warmth) reaches 17.8×
but its shift is only 0.20× the between-image sd. A statistic that moves less
under a real change than the population varies is not a discriminator.

## The confound this does not remove

`unevenness` and `tonal_spread` measure how much brightness varies across the
frame. Lighting is the usual cause, and the cause the messages name — but not
the only one. A shadow across a background, a dark object at the edge of the
shot, and a frame that is 99% skin with nothing to contrast against all move
these numbers without any change in lighting.

**The band is not independent of how much of the frame is skin.** Over 1,195
gate-accepted real images, a contingency table of band against skin-coverage
quartile gives **chi2 = 185.58 on 6 degrees of freedom** (p far below 0.001):

| skin-coverage quartile | median unevenness | EVEN | UNEVEN | HIGHLY_UNEVEN |
|---|---|---|---|---|
| Q1 (median 0.106) | 0.504 | 0.191 | 0.728 | 0.081 |
| Q2 (median 0.628) | 0.663 | 0.101 | 0.621 | **0.279** |
| Q3 (median 0.842) | 0.615 | 0.134 | 0.688 | 0.178 |
| Q4 (median 0.993) | 0.366 | 0.425 | 0.561 | **0.013** |

The relationship is an **inverted U**, which is why the Pearson correlation
looked clean at **r = −0.09** and was misleading: a linear coefficient cannot see
a peak in the middle. The mechanism is scene composition. A frame that is 99%
skin has no non-skin blocks for the brightest and darkest to differ across, so it
measures as even; a frame that is 63% skin has background and edge in it, and
that difference is not a lighting problem.

**A correlation is the wrong instrument for a grouping variable.** The first
version of this module reported r = −0.061 / −0.024 against skin coverage and
concluded the band was a safe grouping variable. The contingency table is what
corrected it, and the correction is pinned by
`tests/test_lighting.py::test_the_module_states_that_the_band_is_not_independent_of_skin_coverage`.

### The skin-masked alternative was measured, and is worse

Restricting both statistics to Chai–Ngan skin pixels does flatten the
composition confound — median unevenness by coverage quartile becomes
0.385 / 0.390 / 0.378 / 0.336, near enough flat. It pays for that twice over:

| | uneven/gain | unmeasurable rate by luma quartile |
|---|---|---|
| whole frame (shipped) | **28.1×** | not applicable |
| skin pixels only | **2.43×** | 0.070 / 0.080 / 0.125 / **0.185** |

Gain invariance collapses eleven-fold, so a dark photo and an unevenly lit
photo become nearly indistinguishable — which is the tone/exposure confound this
design exists to avoid. And the unmeasurable rate climbs from 7.0% in the
darkest quartile to 18.5% in the brightest, which is the **M3.2 defect in a new
shape**: a measurement that fails more often on brighter photographs is a
measurement that fails more often on some people's skin.

The whole frame is shipped because the masked variant trades one defect for two
worse ones, **not because the whole frame is clean.**

## Skin tone

M3.5 asks for a skin-tone estimator alongside the lighting one. **It is refused,
and three independent measurements force the refusal.** Each is reproducible
against the images on disk.

1. **A one-stop exposure shift changes the ITA band for 75.6% of real images**
   (133 of 176 with at least 40 skin pixels). Shift mean +9.78, median +10.37,
   range −16.65 to +14.39, against a band roughly 13 degrees wide.
2. **Grey-world colour constancy makes it worse, not better**: 77.1% band changes
   raw (128/166) → **88.6%** corrected (147/166), mean |shift| 9.96 → 11.47. The
   standard fix for this problem *increases* the rate at which the answer changes.
3. **Between-image ITA variation is only 1.40× within-image variation**
   (sd 9.1 vs 6.5, n=267), and a one-stop shift is 1.5× the within-image sd.
   Classical skin-tone estimation from a photograph is close to noise here.

Two further facts close the door on training one:

- `manifests/all_samples_manifest.csv` has `skin_tone_raw` **empty on all 13,680
  SkinDisNet rows** — 10,079 images, zero tone labels.
- The only tone-labelled dataset in this repository is
  `manifests/ddi_manifest.csv` (656 rows, tones 12/34/56), which is
  `recommended_split: external_benchmark_only`, `commercial_training_allowed=0`,
  `include_in_evaluation=0`, carries a "Do not redistribute" policy, and **has
  no images on disk at all**.

So **skin tone is never inferred from a photograph.** The absence is structural
in three places, not just behavioural:

- `LightingResult` has no field describing the person.
- `LightingResponse` has no skin-tone field and `extra="forbid"`, so a future
  caller cannot add one silently. A test asserts the exact field set and that
  `skin_tone`, `fitzpatrick`, `skin_tone_self_reported`, `complexion` and `ita`
  are all rejected.
- The module source contains no LAB or YCbCr conversion and no tone identifier,
  checked by reading the AST rather than the response. A test asserting "the
  response carries no tone" would still pass if an estimator were added and used
  somewhere else.

## Fairness

M3.5 asks for this estimator "for fairness evaluation". **It cannot serve that
purpose, and the reason is not a missing feature.**

A `per_lighting` breakdown is only meaningful if the grouping variable is
independent of skin tone. That cannot be checked in this repository at all:
**no dataset here has both images and tone labels.** SkinDisNet has 10,079
images and no tone labels; DDI has tone labels on 656 rows and no images. So the
one property the fairness use depends on is **unverifiable here — not
unverified, unverifiable.**

Shipping a band whose tone-independence cannot be tested, and letting an
evaluation harness group by it, would build exactly the defect M3.5 exists to
catch: a `per_lighting` breakdown that is a skin-tone breakdown wearing a
different label.

So **`per_lighting` stays empty**, the fields stay present, and the gate keeps
refusing a model that cannot evidence them. What ships is a photograph-quality
signal for retake guidance, and the module says so.

## The bands

The cuts are **population quantiles measured on the frames the endpoint actually
receives** — the capture gate runs first, so a photo that would have skewed them
never arrives. 1,198 of 1,200 sampled images were accepted (99.83%); the two
skipped were unreadable.

| | p5 | p25 | p50 | p75 | p90 | p95 |
|---|---|---|---|---|---|---|
| `unevenness` | 0.181 | 0.347 | 0.529 | 0.726 | 1.006 | 1.223 |
| `tonal_spread` | 0.312 | 0.529 | 0.813 | 1.270 | 1.809 | 2.217 |

`EVEN` is both statistics at or below their p25 cuts; `HIGHLY_UNEVEN` is either
at or above its p90 cut; everything else is `UNEVEN`. That produces
**19.8% / 66.6% / 13.6%** with a smallest group of 163 — large enough for a
breakdown to be reportable rather than a single stray photograph.

`HIGHLY_UNEVEN` is checked first and uses **either** statistic, because a photo
with one strongly-lit and one strongly-shadowed region is uneven even if its
overall tonal range looks ordinary. `EVEN` requires **both** to be low, because
a frame can be spatially uniform and still carry a very wide tonal range — a
shadow falling across a flat wall.

**These are dataset quantiles, not quality judgements.** The `UNEVEN` band
covering two thirds of the population is a property of the dataset, not a defect
in the photos: the SkinDisNet images are clinical close-ups, and a close-up of
skin under a single lamp is rarely evenly lit.

### The shipped implementation was verified against these quantiles

The thresholds came from a measurement script; the shipped module is a different
implementation of the same formulas. Re-running the **shipped** `estimate_lighting`
over a fresh 1,200-image sample (1,195 measured) gave a worst quantile drift of
**3.2%** and band shares of **21.3% / 64.9% / 13.7%** against the recorded
19.8 / 66.6 / 13.6. The thresholds describe a statistic that is actually being
computed.

`tests/test_lighting.py` pins the four thresholds as literal numbers and pins
`GRID == 3` and `WORK_SIZE == 256`, because a reader who changed the grid or the
working size without re-measuring would change what the band means while every
behavioural test still passed.

## The messages

Every message names the photograph and disclaims the person:

| Band | Message |
|---|---|
| `EVEN` | "The brightness in this photo varies little across the frame, so lighting is unlikely to be hiding detail in it. This describes the photo, not your skin." |
| `UNEVEN` | "The brightness in this photo varies noticeably across the frame. That is usually the lighting, though a shadow or a dark background can do it too. It describes the photo, not your skin — a brighter, more even light would make it easier to read." |
| `HIGHLY_UNEVEN` | "The brightness in this photo varies strongly across the frame, so parts of it are much brighter or darker than others. That is usually the lighting, though what is behind and beside you can do it too. It describes the photo and says nothing about your skin. Retaking it in more even light, with less in the background, would help." |
| not measured | "This photo was too small to measure lighting on, so there is no lighting band to read." |

The messages **do** contain the words "your skin", and that is the point: they
say the band is *not* about it. The test asserts every occurrence is a
disclaimer and that no claim-shaped phrasing appears — a first draft asserted
the phrase was absent and failed on the disclaimer.

An unmeasured frame carries `band: None` rather than a default, because **a
default would read as a measurement.**

**The messages are English-only.** The other photo capabilities' fix hints are
translated through `frontend/lib/captureHints.ts`; there is no frontend page for
this endpoint, so there is nothing to translate yet. Recorded as a leftover.

## Data

**Nothing is persisted.** No row, no image, no audit row.

A lighting band about an identified person's photograph is a new category of
personal data with no deletion path, no export path and no retention rule yet.
The account-deletion cascade would take it with the user, but nothing would let
the user see or remove one entry on its own.

No audit row either: nothing changed state, and a row naming a user alongside an
inference about their photograph is data kept for no requirement.

The cost of not storing is real and is stated rather than hidden: **a user cannot
look back at a past answer.** M3.10 (progress tracking) is where a stored history
belongs, and it should be designed once, with its retention rule, rather than
accumulated here.
`tests/test_lighting_endpoint.py::test_there_is_no_read_endpoint_for_past_lighting_checks`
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

Its rate-limit bucket is `skin_lighting_estimate` (20 per 300s), separate from
`skin_scan`, `skin_type_classify` and `skin_concerns_detect`. A user who has
used their scan allowance must not be refused a lighting measurement for a
reason that has nothing to do with it. It is also the only one of the four that
runs no model at all, so it is the cheapest of them to serve.

## The capture gate

The M3.1 gate runs first, and **a rejection is a 200 carrying the issue codes**,
not a 4xx. The client renders the issue codes through the same translated hints
the report page uses, which is only possible if the response is a normal 200. A
4xx would make the client treat a retake instruction as an error.

**No estimator runs on a rejected photo.** Returning a band for a photo that was
never measured — even `EVEN` — would let a caller read a result that does not
exist. The test replaces the estimator with something that raises.

The two upload checks are not the same check: `sniff_image` reads the first eight
bytes, so a truncated PNG passes it and then fails to decode. That `ValueError`
becomes a 400, not a 500 — a client cannot act on a 500.

## Testing

| File | What it pins |
|---|---|
| `tests/test_lighting.py` (36) | The band rule as a function with both boundary-inclusivity directions, the four thresholds as literals, `GRID`/`WORK_SIZE`, gain invariance on real numbers, the block partition against a hand-computed answer, both statistics against an independent recomputation, the percentile's inclusivity, the absence of any tone estimator or LAB/YCbCr conversion (by AST), the message claims, the closed domain model, the input contract, and the three docstring honesty claims |
| `tests/test_lighting_endpoint.py` (26) | RBAC, consent, the rate-limit bucket's separation from the other three, validation and both error paths, quality rejection as a 200 with no estimator call, the absence of `result_source`/`model_version`/`model_name`/`mock`, the closed response schema including five rejected tone fields, the gate result on a measured response, nothing persisted (counted in the tables), and the absence of a read endpoint |

`LightingResult` and `LightingResponse` are **two objects** and the route copies
fields through, so both are closed and both are tested. A closed domain model
with an open API schema is a guarantee that holds only until someone widens the
schema.

### The statistics are checked against an independent computation

`_statistics` is four lines of arithmetic and every threshold in the module was
cut at what it produces. A mutation that divided `unevenness` by the median
instead of the mean, or `tonal_spread` by the mean instead of the median, moves
both numbers by about 1.5% — far too little for a band to change on any fixture
in the file, so **no band-level test would catch it.** The test recomputes both
from the raw pixels and compares.

The block-partition test uses a **non-square** graded frame, because a
transposed partition of a square frame is the same partition and every photo
fixture in the file is square.

### Mutation verification

**81 mutations over the four files, 12 survivors on the first pass, 0 skipped.**
Eleven of the twelve were genuine test gaps and are now closed; the twelfth is a
provably equivalent mutant, and both facts are recorded rather than rounded off
to "0 survivors".

- **The band-to-message mapping had no test.** The existing message test walked
  three bands and checked each message's *shape* — and the shape is the same for
  all three, so a `_message` switch returning `MESSAGE_EVEN` for `HIGHLY_UNEVEN`
  passed it. That mutation would have told a reader whose photo is strongly
  uneven that "brightness varies little across the frame": the opposite of what
  was measured, in a sentence that sounds like a finding. The new test asserts
  the three messages are distinct and that each band receives its own.
- **`MESSAGE_NOT_MEASURED` was referenced by constant but never asserted.** It is
  the only message returned rather than selected by `_message`, so no band-level
  test reached it and no fixture produced an unmeasured frame. A version saying
  "the band is EVEN" would have told a reader of an unmeasurable photo that their
  lighting was fine.
- **Four survivors were docstring pins asserted as bare substrings**, which is
  the M3.3/M3.4 lesson applied again: `185.58` recurs in the correlation table's
  caption, so replacing the sentence carrying the degrees of freedom left the
  figure present; `13,680` names the row count as well as the label count, so
  "empty on some rows" survived a test that only looked for the number. Each is
  now asserted as the exact expression that carries the claim.
- **The remaining survivors were endpoint contract gaps**: `measured` on a
  rejected photo, `accepted` on an unmeasured one, the safety notice's
  disclaimer, the magic-byte guard's own message, and the closure of `status`.
  Each was a field a client branches on or a sentence a reader trusts, and each
  passed the suite while carrying a wrong value.
- **The one surviving mutation is equivalent, and that is a finding rather than
  a gap.** Swapping the `HIGHLY_UNEVEN` and `EVEN` checks in `_band` changes
  nothing, because the two conditions are unsatisfiable together: `EVEN` needs
  both statistics at or below their p25 cuts and `HIGHLY_UNEVEN` fires on either
  at or above its p90 cut, with `EVEN_* < HIGHLY_*` on both axes. The order
  therefore carries no behaviour. `test_the_two_band_branches_can_never_both_fire`
  pins the disjointness rather than the order, so an edit that moved a cut far
  enough to overlap the ranges fails a test instead of silently making a
  previously-harmless reorder change what a reader is told.

A re-run of the 12 survivors plus 4 already-killed sanity mutations gave **15
killed, 1 surviving (the equivalent mutant), 0 skipped**, with all four target
files sha256-verified against their pre-run state.

## What this is not

- **No lighting correction.** These statistics describe a photograph; they do
  not fix one. Correction would need a model, and every threshold in
  `config/eval_gates.yaml` is `null`, so nothing can serve.
- **No skin tone, inferred or otherwise.** See "Skin tone" above.
- **No fairness grouping variable.** See "Fairness" above.
- **No stored history.** See "Data" above.
- **No frontend page.** The endpoint is API-only, like `/api/v1/skin/concerns`.

## What would make the tone half real

1. A consented, licensed dataset with **both images and tone labels**, split by
   person. Nothing in this repository qualifies.
2. An estimator whose output is invariant to exposure, or a measurement showing
   the invariance holds — the current evidence says the opposite.
3. The owner choosing `min_per_skin_tone_macro_f1` and
   `min_per_lighting_macro_f1` in `config/eval_gates.yaml`. Until then nothing
   can be activated, which is the intended state.

A **self-reported** tone field is the honest alternative, and it is deliberately
not built yet: DDI's `12`/`34`/`56` codes are a research encoding the manifest
preserves raw and never names, so they cannot be imported as a product
vocabulary; and no consumer exists — `SkinProfile` has no tone column, and the
recommendation engine that would read one belongs to M3.7/M3.8.
