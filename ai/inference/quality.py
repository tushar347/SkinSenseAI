"""The capture gate: is this photo usable for skin analysis?

M3.1 asks for blur, lighting, occlusion, angle and resolution checks with
user-friendly fix hints. M3.2 asks for not-skin / out-of-distribution rejection.
What is here is what can be measured honestly with classical image statistics on
a CPU, and every threshold was chosen by measuring it against the 10,079 real
SkinDisNet images rather than by picking a round number.

**A face gate is deliberately not built, and the reason is measured, not
assumed.** The roadmap line says "single face present". The training data is
body-skin close-ups — arms, hands, nails, torso — and a frontal Haar cascade
fires on **2.0% of a 400-image sample, every hit of which was a false positive on
skin texture** (inspected individually). A "a face must be present" rule would
therefore reject roughly 98% of the distribution the model was trained on, which
is not a quality gate but a product change. Detection is also the near neighbour
of the capability the product principle forbids outright: no face recognition,
no identity matching, no face-embedding storage. The gate checks what can be
checked and leaves "is this a face" to the owner's product decision; it is
recorded in `docs/AI_DATA_STRATEGY.md`.

**Occlusion and angle are not built.** Both need facial landmarks, which is the
same dependency the face gate would need. Reporting a number that is really a
guess would be worse than reporting nothing.

The old blur metric is kept in spirit and fixed in substance. It was
`sum(i*i*count)` over a `FIND_EDGES` histogram against a threshold of 8.0, and
**it could never fire**: a flat grey 512x512 image scored 127.75 and the
minimum across real photos was 71.1. The cause is that Pillow's `Kernel` filter
leaves the outermost pixel ring **unfiltered**, so a perfectly flat image comes
back with a border of 128 — verified pixel by pixel (corner 128, edge 128,
interior 0). A rule that never fires is worse than a missing rule, because it
reads as coverage. `sharpness` is the variance of a Laplacian **with that
border cropped**, which is 0.0 for a flat image.

The skin-colour signal is **measured and stored but never used to reject**. Over
the real dataset a Chai–Ngan YCbCr box rejects 11.4% of images at a 5% floor,
and the rejection rate by luminance quartile is 17 / 13 / 24 / 37 — the
brightest quartile is rejected at more than twice the rate of the darkest. A
gate whose rejection rate correlates with how a person's skin photographs is not
a quality gate. It is kept as a signal for evaluation and reported to nobody.
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageStat, UnidentifiedImageError

from backend.app.schemas import ImageQualityResult

# Every metric is computed on a copy scaled so the shorter side is this long.
# Laplacian variance is resolution-dependent — the same scene sampled finer has
# a higher variance — so a threshold measured at one size means nothing at
# another. A phone photo is 4000x3000 and a dataset crop is 512x512; both must
# be judged against the same number.
WORK_SIZE = 256

# 224 is the classifier's input edge (`ai/inference/preprocessing.py`). Below it
# the image is upscaled to fit, which invents detail rather than recovering it.
MIN_DIMENSION = 224

# Sharpness floor. Measured on 800 real dataset images: min 2.30, 0.5% 3.10,
# 1% 3.38, median 53.9. Measured on the same images blurred: radius 2 gives
# median 1.2, radius 3 median 0.7, radius 4 max 1.1. A floor of 3.0 therefore
# rejects **0.5% of real skin photos** (4 of 800) in exchange for catching
# everything blurred at radius 3 or more and most of radius 2. That cost is real
# and is recorded rather than hidden: the gate refuses one legitimate photo in
# two hundred.
MIN_SHARPNESS = 3.0

# Mean luminance, 0-255. Deliberately wide: the real data spans 46 to 227, so
# neither bound fires on a usable photo. They exist to reject a frame that is
# genuinely black or genuinely white, which the clipping rule below also
# catches from a different direction.
MIN_BRIGHTNESS = 25.0
MAX_BRIGHTNESS = 235.0

# Share of pixels at pure black or pure white. Real data: 95% 0.379, max 0.665.
# A UI screenshot of a mostly-white page measures 0.821 and a blank frame 1.0.
# 0.80 leaves 0.135 of headroom above the real maximum and still catches the
# screenshot. This is the narrowest margin in the gate and is stated as such.
MAX_CLIPPED_FRACTION = 0.80

# Share of the image covered by its eight most common colours. Real data: median
# 0.093, 95% 0.391, max 0.668. A screenshot measures 0.997, a document 0.999, a
# chart 0.989, a solid frame 1.000. This is the cleanest separation in the gate
# — 0.32 of headroom — and it is what rejects flat digital images, which is the
# M3.2 "screenshots" case that does not need a learned model.
MAX_FLATNESS = 0.85

# Chai–Ngan YCbCr skin box. Used only to compute a signal that is stored for
# evaluation. It is **not** a gate; see the module docstring.
_SKIN_CB = (77, 127)
_SKIN_CR = (133, 173)

_LAPLACIAN = (3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0]


def _working_copy(image: Image.Image) -> Image.Image:
    """A small RGB copy every metric is computed on."""
    copy = image.convert("RGB")
    copy.thumbnail((WORK_SIZE, WORK_SIZE), Image.Resampling.BILINEAR)
    return copy


def _sharpness(image: Image.Image) -> float:
    """Variance of the Laplacian, with the unfiltered border cropped away.

    The crop is the whole point. `ImageFilter.Kernel` writes the source value
    back into the outermost pixel ring rather than filtering it, so a flat image
    yields a ring of 128 around a field of 0 — a "variance" of 946 where the
    true answer is 0. Cropping one pixel removes the artifact exactly.
    """
    laplacian = image.convert("L").filter(ImageFilter.Kernel(*_LAPLACIAN, scale=1))
    width, height = laplacian.size
    if width < 3 or height < 3:
        return 0.0
    return ImageStat.Stat(laplacian.crop((1, 1, width - 1, height - 1))).stddev[0] ** 2


def _clipped_fraction(image: Image.Image) -> float:
    """Share of pixels at pure black or pure white."""
    histogram = image.convert("L").histogram()
    total = sum(histogram)
    if not total:
        return 1.0
    return (histogram[0] + histogram[255]) / total


def _flatness(image: Image.Image) -> float:
    """Share of the image covered by its eight most common colours.

    A photograph of skin has a continuous tonal range and spreads over thousands
    of distinct colours. A screenshot, a document, a chart or a blank frame is
    built from a handful of flat fills, and this number says so without any
    learned model.
    """
    colours = image.getcolors(maxcolors=WORK_SIZE * WORK_SIZE)
    if colours is None:
        return 0.0
    colours.sort(reverse=True)
    total = sum(count for count, _ in colours)
    if not total:
        return 1.0
    return sum(count for count, _ in colours[:8]) / total


def _skin_fraction(image: Image.Image) -> float:
    """Share of pixels inside the Chai–Ngan YCbCr skin box.

    A signal, never a gate — see the module docstring for the measurement that
    made it unusable as one. Computed with a lookup table per channel and a
    multiply, so it costs no Python-level pixel loop.
    """
    _, cb, cr = image.convert("YCbCr").split()
    cb_mask = cb.point(lambda value: 255 if _SKIN_CB[0] <= value <= _SKIN_CB[1] else 0)
    cr_mask = cr.point(lambda value: 255 if _SKIN_CR[0] <= value <= _SKIN_CR[1] else 0)
    return ImageStat.Stat(ImageChops.multiply(cb_mask, cr_mask)).mean[0] / 255.0


def assess_image_quality(image_bytes: bytes) -> ImageQualityResult:
    """Assess one upload and say what, if anything, would make it usable.

    Raises `ValueError` when the bytes are not a readable image. That is a
    caller-input error and the route turns it into a 400 — the upload was
    rejected, not the request.
    """
    try:
        image = Image.open(BytesIO(image_bytes))
        width, height = image.size
        working = _working_copy(image)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a readable image.") from exc

    sharpness = _sharpness(working)
    brightness = ImageStat.Stat(working.convert("L")).mean[0]
    clipped = _clipped_fraction(working)
    flatness = _flatness(working)

    issues: list[str] = []
    if min(width, height) < MIN_DIMENSION:
        issues.append("IMAGE_TOO_SMALL")
    if sharpness < MIN_SHARPNESS:
        issues.append("IMAGE_BLURRY")
    if brightness < MIN_BRIGHTNESS:
        issues.append("IMAGE_TOO_DARK")
    if brightness > MAX_BRIGHTNESS:
        issues.append("IMAGE_TOO_BRIGHT")
    if clipped > MAX_CLIPPED_FRACTION:
        issues.append("IMAGE_CLIPPED")
    if flatness > MAX_FLATNESS:
        issues.append("NOT_A_PHOTO")

    return ImageQualityResult(
        accepted=not issues,
        issues=issues,
        width=width,
        height=height,
        brightness=round(brightness, 2),
        sharpness=round(sharpness, 3),
        clipped_fraction=round(clipped, 4),
        flatness=round(flatness, 4),
        skin_fraction=round(_skin_fraction(working), 4),
    )


__all__ = [
    "MAX_BRIGHTNESS",
    "MAX_CLIPPED_FRACTION",
    "MAX_FLATNESS",
    "MIN_BRIGHTNESS",
    "MIN_DIMENSION",
    "MIN_SHARPNESS",
    "WORK_SIZE",
    "assess_image_quality",
]
