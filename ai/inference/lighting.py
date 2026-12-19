"""The M3.5 lighting estimator: a property of the photograph, measured honestly.

## What this module is, stated plainly

A classical, whole-frame measurement of how evenly a photograph is lit. **No
torch, no trained artifact, no registry row, no environment-variable path** —
there is nothing to load and therefore nothing to refuse. Every number it
returns was chosen by measuring it against the 10,079 real SkinDisNet JPEGs on
disk, and the measurements are in `docs/models/lighting.md`.

That is a real difference from the other three capabilities in this package.
Skin type, concerns and the condition classifier all resolve a model through the
registry and refuse when it cannot serve. This one computes a statistic, so its
failure modes are arithmetic rather than governance: bytes that are not a
readable image raise `ValueError` and the route turns that into a 400.

## What this actually measures, and the confound it does not remove

`unevenness` and `tonal_spread` measure **how much the brightness varies across
the frame**. Lighting is the usual cause of that, and it is the cause the
messages name — but it is not the only one. A shadow across a background, a
dark object at the edge of the shot, and a frame that is 99% skin with nothing
to contrast against all move these numbers without any change in lighting.

That is not a caveat added for completeness. It was measured, and the first
version of this module got it wrong.

**The band is not independent of how much of the frame is skin.** Over 1,195
gate-accepted real images, a contingency table of band against skin-coverage
quartile gives **chi2 = 185.58 on 6 degrees of freedom** (p far below 0.001):

| skin-coverage quartile | median unevenness | EVEN | UNEVEN | HIGHLY_UNEVEN |
|---|---|---|---|---|
| Q1 (median 0.106) | 0.504 | 0.191 | 0.728 | 0.081 |
| Q2 (median 0.628) | 0.663 | 0.101 | 0.621 | **0.279** |
| Q3 (median 0.842) | 0.615 | 0.134 | 0.688 | 0.178 |
| Q4 (median 0.993) | 0.366 | 0.425 | 0.561 | **0.013** |

The relationship is an **inverted U**, which is why the correlation reported
below looked clean at r = −0.09 and was misleading: a linear coefficient cannot
see a peak in the middle. The mechanism is scene composition. A frame that is
99% skin has no non-skin blocks for the brightest and darkest to differ across,
so it measures as even; a frame that is 63% skin has background and edge in it,
and that difference is not a lighting problem.

**Restricting both statistics to skin pixels was measured, and it is worse.**
It does flatten the composition confound — median unevenness by coverage
quartile becomes 0.385 / 0.390 / 0.378 / 0.336, near enough flat. But it pays
for that twice over:

| | uneven/gain | unmeasurable rate by luma quartile |
|---|---|---|
| whole frame (shipped) | **28.1×** | not applicable |
| skin pixels only | **2.43×** | 0.070 / 0.080 / 0.125 / **0.185** |

Gain invariance collapses eleven-fold, so a dark photo and an unevenly lit photo
become nearly indistinguishable — which is the tone/exposure confound this
design exists to avoid. And the unmeasurable rate climbs from 7.0% in the
darkest quartile to 18.5% in the brightest, which is the M3.2 defect in a new
shape: a measurement that fails more often on brighter photographs is a
measurement that fails more often on some people's skin.

## Why this cannot be a fairness grouping variable, and why that is the point

M3.5 asks for this estimator "for fairness evaluation". **It cannot serve that
purpose, and the reason is not a missing feature.**

A `per_lighting` breakdown is only meaningful if the grouping variable is
independent of skin tone. That cannot be checked in this repository at all:
**no dataset here has both images and tone labels.** SkinDisNet has 10,079
images and `skin_tone_raw` empty on all 13,680 rows; DDI has tone labels on 656
rows and no images on disk. So the one property the fairness use depends on is
unverifiable here — not unverified, unverifiable.

Shipping a band whose tone-independence cannot be tested, and letting an
evaluation harness group by it, would build exactly the defect M3.5 exists to
catch: a `per_lighting` breakdown that is a skin-tone breakdown wearing a
different label. So **`per_lighting` stays empty**, the fields stay present, and
the gate keeps refusing a model that cannot evidence them. What this module
ships is a photograph-quality signal for retake guidance, and it says so.

## Why skin tone is not in this module, and why that is measured

M3.5's roadmap line asks for "Skin tone + lighting estimator (Fitzpatrick-style)
for fairness evaluation, shade-aware recommendations and lighting correction".
The lighting half is built. **The skin-tone half is refused, and the refusal is
measured rather than asserted** — three independent findings, each reproducible
against the images on disk:

1. **A one-stop exposure shift changes the ITA band for 75.6% of real images**
   (133 of 176 with at least 40 skin pixels). Shift mean +9.78, median +10.37,
   range −16.65 to +14.39, against a band roughly 13 degrees wide.
2. **Grey-world colour constancy makes it worse, not better**: 77.1% band changes
   raw (128/166) → **88.6%** corrected (147/166), mean |shift| 9.96 → 11.47. The
   standard fix for this problem increases the rate at which the answer changes.
3. **Between-image ITA variation is only 1.40× within-image variation**
   (sd 9.1 vs 6.5, n=267), and a one-stop shift is 1.5× the within-image sd.
   Classical skin-tone estimation from a photograph is close to noise here.

Two further facts close the door on training one. `manifests/all_samples_manifest.csv`
has `skin_tone_raw` **empty on all 13,680 SkinDisNet rows** — 10,079 images,
zero tone labels. The only tone-labelled dataset in this repository is
`manifests/ddi_manifest.csv` (656 rows, tones 12/34/56), which is
`recommended_split: external_benchmark_only`, `commercial_training_allowed=0`,
`include_in_evaluation=0`, carries a "Do not redistribute" policy, and **has no
images on disk at all**.

So skin tone ships as a **self-reported questionnaire field**
(`skin_profiles.skin_tone_self_reported`) and as a fairness-evaluation group
label. It is never inferred from a photograph. `tests/test_lighting.py` pins that
absence by reading this module's source, for the same reason
`tests/test_quality.py` pins the absence of a face detector: a test that asserted
"no tone is returned" would still pass if an estimator were added and used
somewhere else.

## Why the statistics are gain-invariant, and why that is the whole design

The confound is one operation. **A global multiplicative gain is photometrically
the same as a darker skin tone under the same light.** No estimator reading
absolute pixel level can tell them apart — which is exactly why ITA moved bands
for three images in four.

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

They are also not linear proxies for skin coverage or exposure, which is the
property that let them be considered for a grouping variable at all:

| statistic | r with skin coverage (n=300) | (n=1198) | r with luma (n=1198) |
|---|---|---|---|
| `unevenness` | −0.061 | −0.024 | −0.182 |
| `tonal_spread` | −0.060 | −0.005 | −0.260 |
| `luma_mean` (rejected) | −0.400 | −0.386 | 1.000 |

**Read that table with the contingency table above, not instead of it.** The
correlations are small because the relationship is not linear; the chi2 of 185.58
is the finding. A correlation is the wrong instrument for a grouping variable,
and reporting it as though it settled the question was this module's first
mistake.

`luma_mean` is deliberately **not reported**, even as a diagnostic. A number
that tracks how a person's skin photographs does not belong in a payload that a
reader might mistake for a fairness-safe measurement, and M3.2 already refused
the Chai–Ngan skin box as a gate for the same measured reason.

## Why the whole frame, and not the skin pixels

An earlier measurement pass computed L\\*a\\*b\\* over Chai–Ngan skin pixels and
reported encouraging validity ratios. That was the wrong population. The
mask's rejection rate by luminance quartile is **0.027 / 0.093 / 0.080 / 0.320**
and it correlates with whole-frame luminance at **r = −0.507**, so any statistic
computed on it inherits a dependence on how a person's skin photographs.

Restricting *these two* statistics to the mask was then measured directly, and
the result is in the confound section above: the composition confound flattens,
gain invariance collapses from 28.1× to 2.43×, and the unmeasurable rate climbs
from 7.0% to 18.5% between the darkest and brightest luminance quartiles. The
whole frame is shipped because the masked variant trades one defect for two
worse ones, not because the whole frame is clean.

The same pass found `a*` (redness) whole-frame has a validity/reliability ratio
of only **6.0×** and an exposure shift of **0.14×** the between-image sd. Redness
is not a lighting measure and is not computed here. `b*` (warmth) reaches 17.8×
but its shift is only 0.20× the between-image sd, so it is dropped too: a
statistic that moves less under a real change than the population varies is not
a discriminator.

## What the bands mean, and what they do not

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

**A band describes how evenly this photograph is lit. It says nothing about the
person in it**, and no message here claims otherwise. The `UNEVEN` band covering
two thirds of the population is a property of the dataset, not a defect in the
photos: the SkinDisNet images are clinical close-ups, and a close-up of skin
under a single lamp is rarely evenly lit.

## What this is not

**No lighting correction.** These statistics describe a photograph; they do not
fix one. Correction would need a model, and every threshold in
`config/eval_gates.yaml` is `null`, so nothing can serve.

**`per_lighting` in the evaluation report stays empty.** Filling it means
applying this estimator to a labelled evaluation set from inside the harness,
which is an M3.14 harness change rather than a change here. The fields remain
present and empty, which is exactly what the gate requires — "not measured" must
never read as "measured and fine".
"""

from __future__ import annotations

from io import BytesIO
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

# Every metric is computed on a copy scaled so the shorter side is this long.
# Shared with the capture gate (`ai/inference/quality.py::WORK_SIZE`) and for the
# same reason: a threshold measured at one size means nothing at another.
WORK_SIZE = 256

# The block partition the spatial statistic uses. 3x3 is coarse enough that a
# single freckle cannot dominate a block and fine enough to see a window on one
# side of a frame. It was not tuned: the measurement used 3x3, so the thresholds
# below are only valid at 3x3, and `tests/test_lighting.py` pins the constant
# rather than letting a future reader change it without re-measuring.
GRID = 3

# Below this many pixels a statistic is arithmetic on noise. A 256x256 working
# copy always clears it; the guard exists for a caller that passes something
# degenerate through a future code path.
MIN_PIXELS = 16

# Population quantiles measured on the 1,198 gate-accepted real images.
#
# `EVEN_*` are the 25th percentile of each statistic, `HIGHLY_UNEVEN_*` the 90th.
# They are **not** quality thresholds and were not chosen for how they feel: they
# are the points at which this dataset splits into a small evenly-lit group, a
# large middle and a small strongly-uneven group. Changing either one without
# re-measuring changes what the band means.
EVEN_UNEVENNESS = 0.35
HIGHLY_UNEVEN_UNEVENNESS = 1.01
EVEN_TONAL_SPREAD = 0.53
HIGHLY_UNEVEN_TONAL_SPREAD = 1.81

LightingBand = Literal["EVEN", "UNEVEN", "HIGHLY_UNEVEN"]

MESSAGE_EVEN = (
    "The brightness in this photo varies little across the frame, so lighting is "
    "unlikely to be hiding detail in it. This describes the photo, not your skin."
)

MESSAGE_UNEVEN = (
    "The brightness in this photo varies noticeably across the frame. That is "
    "usually the lighting, though a shadow or a dark background can do it too. "
    "It describes the photo, not your skin — a brighter, more even light would "
    "make it easier to read."
)

MESSAGE_HIGHLY_UNEVEN = (
    "The brightness in this photo varies strongly across the frame, so parts of "
    "it are much brighter or darker than others. That is usually the lighting, "
    "though what is behind and beside you can do it too. It describes the photo "
    "and says nothing about your skin. Retaking it in more even light, with less "
    "in the background, would help."
)

MESSAGE_NOT_MEASURED = (
    "This photo was too small to measure lighting on, so there is no lighting "
    "band to read."
)


class LightingResult(BaseModel):
    """One lighting measurement, before it becomes an API response.

    `band` is a property of the photograph. There is deliberately no field that
    describes the person, and `unevenness`/`tonal_spread` are ratios rather than
    absolute levels for the reason the module docstring measures: an absolute
    level tracks how a person's skin photographs.

    `measured` is false when the frame had too few pixels to compute anything
    meaningful, and in that case the band is `None` rather than a default. A
    default would read as a measurement.
    """

    measured: bool
    band: LightingBand | None = None
    unevenness: float | None = None
    tonal_spread: float | None = None
    message: str


def _percentile(histogram: list[int], quantile: float) -> float:
    """The value below which `quantile` of the histogram's mass lies."""
    total = sum(histogram)
    if not total:
        return 0.0
    target = quantile * total
    running = 0
    for value, count in enumerate(histogram):
        running += count
        if running >= target:
            return float(value)
    return float(len(histogram) - 1)


def _block_means(grey: Image.Image) -> list[float]:
    """Mean luminance of each cell of a `GRID` x `GRID` partition."""
    width, height = grey.size
    means: list[float] = []
    for row in range(GRID):
        for column in range(GRID):
            box = (
                column * width // GRID,
                row * height // GRID,
                (column + 1) * width // GRID,
                (row + 1) * height // GRID,
            )
            histogram = grey.crop(box).histogram()
            total = sum(histogram)
            if not total:
                continue
            means.append(sum(value * count for value, count in enumerate(histogram)) / total)
    return means


def _statistics(grey: Image.Image) -> tuple[float, float]:
    """`(unevenness, tonal_spread)`, both gain-invariant ratios.

    `unevenness` is the spread of the block means divided by the frame mean. A
    global gain multiplies every block and the mean by the same factor, so the
    ratio does not move — which is the whole reason this statistic can be used
    as a lighting label without being a skin-tone label.

    `tonal_spread` is `(p95 - p5) / p50` of the luminance histogram, invariant
    for the same reason. It measures the same underlying property as
    `unevenness` from a different direction (tonal rather than spatial) and the
    two correlate at r = 0.858, so they are reported as two views of one signal
    rather than as independent evidence.
    """
    histogram = grey.histogram()
    total = sum(histogram)
    if not total:
        return 0.0, 0.0
    mean = sum(value * count for value, count in enumerate(histogram)) / total
    p5 = _percentile(histogram, 0.05)
    p50 = _percentile(histogram, 0.50)
    p95 = _percentile(histogram, 0.95)

    # The divisor is floored at 1.0 rather than at 0.0: a pure-black frame has a
    # mean of 0, and a ratio with a zero denominator is undefined rather than
    # "infinitely uneven". Such a frame is refused by the capture gate long
    # before it reaches here, so this only decides what an impossible input
    # returns instead of raising.
    denominator = max(mean, 1.0)
    blocks = _block_means(grey)
    if not blocks:
        return 0.0, (p95 - p5) / max(p50, 1.0)
    unevenness = (max(blocks) - min(blocks)) / denominator
    tonal_spread = (p95 - p5) / max(p50, 1.0)
    return unevenness, tonal_spread


def _band(unevenness: float, tonal_spread: float) -> LightingBand:
    """The band these two statistics fall in.

    A module-level function for the reason `_abstains` and `_detected` are one
    in the skin-type and concern modules: the decision that decides what a reader
    is told must be reachable from a test without constructing an image, so the
    rule and the measurement cannot drift apart. Unlike those two, this rule is
    reachable in production — there is no artifact to refuse — but keeping the
    shape identical is what stops the four capabilities from diverging.

    `HIGHLY_UNEVEN` is checked first and uses **either** statistic, because a
    photo with one strongly-lit and one strongly-shadowed region is uneven even
    if its overall tonal range looks ordinary. `EVEN` requires **both** to be
    low, because a frame can be spatially uniform and still carry a very wide
    tonal range — a shadow falling across a flat wall.
    """
    if (
        unevenness >= HIGHLY_UNEVEN_UNEVENNESS
        or tonal_spread >= HIGHLY_UNEVEN_TONAL_SPREAD
    ):
        return "HIGHLY_UNEVEN"
    if unevenness <= EVEN_UNEVENNESS and tonal_spread <= EVEN_TONAL_SPREAD:
        return "EVEN"
    return "UNEVEN"


def _message(band: LightingBand) -> str:
    if band == "EVEN":
        return MESSAGE_EVEN
    if band == "HIGHLY_UNEVEN":
        return MESSAGE_HIGHLY_UNEVEN
    return MESSAGE_UNEVEN


def estimate_lighting(image_bytes: bytes) -> LightingResult:
    """Measure how evenly one photograph is lit.

    Raises `ValueError` when the bytes are not a readable image, for the same
    reason `assess_image_quality` does: that is a caller-input error, and the
    route turns it into a 400 rather than a result that looks like a measurement.
    """
    try:
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
        image.thumbnail((WORK_SIZE, WORK_SIZE), Image.Resampling.BILINEAR)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a readable image.") from exc

    if image.width * image.height < MIN_PIXELS:
        return LightingResult(measured=False, message=MESSAGE_NOT_MEASURED)

    unevenness, tonal_spread = _statistics(image.convert("L"))
    band = _band(unevenness, tonal_spread)
    return LightingResult(
        measured=True,
        band=band,
        unevenness=round(unevenness, 4),
        tonal_spread=round(tonal_spread, 4),
        message=_message(band),
    )


__all__ = [
    "EVEN_TONAL_SPREAD",
    "EVEN_UNEVENNESS",
    "GRID",
    "HIGHLY_UNEVEN_TONAL_SPREAD",
    "HIGHLY_UNEVEN_UNEVENNESS",
    "MIN_PIXELS",
    "MESSAGE_EVEN",
    "MESSAGE_HIGHLY_UNEVEN",
    "MESSAGE_NOT_MEASURED",
    "MESSAGE_UNEVEN",
    "WORK_SIZE",
    "LightingBand",
    "LightingResult",
    "estimate_lighting",
    "_band",
    "_statistics",
]
