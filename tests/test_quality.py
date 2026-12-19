"""The capture gate: what it rejects, what it accepts, and why each threshold is where it is.

Every threshold in `ai/inference/quality.py` was chosen by measuring it against
the 10,079 real SkinDisNet images, and this file pins the behaviour those
measurements produced. The tests that would have passed against the *old* gate
are the interesting ones: it accepted a flat grey square, a UI screenshot and a
heavily blurred photo, because its blur metric could never fire.

The gate is deliberately narrow. It checks resolution, sharpness, lighting,
clipping and flatness. It does **not** check for a face, occlusion or angle, and
`test_no_face_detection_exists_anywhere_in_the_gate` pins that absence rather
than leaving it to a code review: the product principle forbids face
recognition, identity matching and face-embedding storage, and a detector is the
near neighbour of all three.
"""

from __future__ import annotations

import random
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFilter

from ai.inference.quality import (
    MAX_BRIGHTNESS,
    MAX_CLIPPED_FRACTION,
    MAX_FLATNESS,
    MIN_BRIGHTNESS,
    MIN_DIMENSION,
    MIN_SHARPNESS,
    WORK_SIZE,
    assess_image_quality,
)


def _png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def photo(size=(400, 400), seed: int = 2026) -> bytes:
    """A deterministic noise field — the cheapest thing that reads as a photograph."""
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (
                rng.randint(60, 200),
                rng.randint(60, 200),
                rng.randint(60, 200),
            )
    return _png(image)


def flat(size=(400, 400), colour=(128, 128, 128)) -> bytes:
    return _png(Image.new("RGB", size, colour))


# --- the defect that made the old gate decorative ------------------------------


def test_a_flat_image_is_rejected() -> None:
    """The old gate accepted this. Its blur metric scored a flat grey 512x512 at
    127.75 against a threshold of 8.0, so the rule could never fire."""
    result = assess_image_quality(flat())
    assert result.accepted is False
    assert "IMAGE_BLURRY" in result.issues
    assert "NOT_A_PHOTO" in result.issues


def test_sharpness_of_a_flat_image_is_exactly_zero() -> None:
    """The Laplacian variance is 0.0 only because the unfiltered border is cropped.

    Pillow's `Kernel` writes the source value back into the outermost pixel ring
    instead of filtering it, so an uncropped flat image measures 945.98. This
    asserts the crop is doing its job; without it the metric is a constant, not
    a measurement.
    """
    result = assess_image_quality(flat())
    assert result.sharpness == 0.0


def test_a_blurred_photo_is_rejected_and_a_sharp_one_is_not() -> None:
    """The separation the old metric did not have.

    Measured on 800 real dataset images: sharp photos have a minimum sharpness of
    2.30 and a median of 53.9; the same images blurred at radius 3 have a median
    of 0.7 and at radius 4 a maximum of 1.1. The floor of 3.0 sits between them.
    """
    rng = random.Random(7)
    image = Image.new("RGB", (400, 400))
    pixels = image.load()
    for y in range(400):
        for x in range(400):
            pixels[x, y] = (rng.randint(60, 200), rng.randint(60, 200), rng.randint(60, 200))

    sharp = assess_image_quality(_png(image))
    blurred = assess_image_quality(_png(image.filter(ImageFilter.GaussianBlur(4))))

    assert sharp.accepted is True, sharp.issues
    assert blurred.accepted is False
    assert "IMAGE_BLURRY" in blurred.issues
    assert blurred.sharpness < MIN_SHARPNESS <= sharp.sharpness


def test_sharpness_is_resolution_independent() -> None:
    """Every metric is computed at `WORK_SIZE`, so a threshold means the same
    thing for a 512x512 crop and a 4000x3000 phone photo.

    Laplacian variance is resolution-dependent — the same scene sampled finer has
    a higher variance — so a threshold measured at one size means nothing at
    another. Without the downscale, a large photo would pass a floor that a
    small crop of the same scene failed.

    The two images must be **the same scene at two sizes**. An earlier version of
    this test generated two independent noise fields, one 400x400 and one
    1600x1600, and asserted they landed within a factor of ten. They measured
    562 and 36 — a ratio of 15.5 — because independent per-pixel noise at a
    larger size has a different spatial frequency content, not because the
    metric was resolution-dependent. The test was measuring its own fixture.
    Resizing one image keeps the scene fixed and isolates the property.
    """
    rng = random.Random(31)
    image = Image.new("RGB", (1600, 1600))
    pixels = image.load()
    for y in range(1600):
        for x in range(1600):
            pixels[x, y] = (rng.randint(60, 200), rng.randint(60, 200), rng.randint(60, 200))

    large = assess_image_quality(_png(image))
    small = assess_image_quality(_png(image.resize((256, 256), Image.Resampling.BILINEAR)))

    assert large.sharpness is not None and small.sharpness is not None
    assert small.accepted is large.accepted is True
    # Both are reduced to the same working size before the Laplacian runs, so the
    # values must agree closely. Measured: 24.10 and 25.30, a ratio of 0.95.
    ratio = max(large.sharpness, small.sharpness) / max(min(large.sharpness, small.sharpness), 1e-9)
    assert ratio < 1.5, f"sharpness changed by {ratio:.2f}x with resolution"


# --- resolution ---------------------------------------------------------------


def test_an_image_below_the_classifier_input_is_rejected() -> None:
    """224 is the classifier's input edge; below it the image is upscaled, which
    invents detail rather than recovering it."""
    result = assess_image_quality(photo((MIN_DIMENSION - 1, MIN_DIMENSION - 1)))
    assert result.accepted is False
    assert "IMAGE_TOO_SMALL" in result.issues


def test_an_image_exactly_at_the_limit_is_measured_not_rejected() -> None:
    result = assess_image_quality(photo((MIN_DIMENSION, MIN_DIMENSION)))
    assert "IMAGE_TOO_SMALL" not in result.issues


def test_the_reported_dimensions_are_the_original_ones() -> None:
    """The metrics are computed on a 256-pixel copy, but the reported width and
    height must describe what was uploaded — otherwise the user is told their
    4000x3000 photo was 256x256."""
    result = assess_image_quality(photo((1600, 900)))
    assert (result.width, result.height) == (1600, 900)


# --- lighting -----------------------------------------------------------------


def test_a_dark_image_is_rejected() -> None:
    rng = random.Random(11)
    image = Image.new("RGB", (400, 400))
    pixels = image.load()
    for y in range(400):
        for x in range(400):
            value = rng.randint(0, 12)
            pixels[x, y] = (value, value, value)
    result = assess_image_quality(_png(image))
    assert result.accepted is False
    assert "IMAGE_TOO_DARK" in result.issues


def test_a_bright_image_is_rejected() -> None:
    rng = random.Random(12)
    image = Image.new("RGB", (400, 400))
    pixels = image.load()
    for y in range(400):
        for x in range(400):
            value = rng.randint(244, 255)
            pixels[x, y] = (value, value, value)
    result = assess_image_quality(_png(image))
    assert result.accepted is False
    assert "IMAGE_TOO_BRIGHT" in result.issues


def test_the_lighting_bounds_are_wider_than_the_real_data() -> None:
    """Real SkinDisNet images span a mean luminance of 46 to 227, so neither
    bound fires on a usable photo. They exist for a frame that is genuinely
    black or genuinely white, which the clipping rule also catches from another
    direction."""
    assert MIN_BRIGHTNESS < 46
    assert MAX_BRIGHTNESS > 227


# --- M3.2: not-skin / out-of-distribution -------------------------------------


def test_a_ui_screenshot_is_rejected() -> None:
    """A screenshot is the M3.2 case that needs no learned model: it is built
    from flat fills, so its eight most common colours cover almost all of it."""
    image = Image.new("RGB", (512, 512), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for row in range(6):
        draw.rectangle([40, 60 + row * 44, 400 - row * 30, 78 + row * 44], fill=(30, 30, 30))
    draw.rectangle([40, 340, 220, 384], fill=(37, 99, 235))

    result = assess_image_quality(_png(image))
    assert result.accepted is False
    assert "NOT_A_PHOTO" in result.issues


def test_a_document_is_rejected() -> None:
    image = Image.new("RGB", (512, 512), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    for row in range(18):
        draw.rectangle([50, 40 + row * 24, 460, 46 + row * 24], fill=(120, 120, 120))

    result = assess_image_quality(_png(image))
    assert result.accepted is False
    assert "NOT_A_PHOTO" in result.issues


def test_a_solid_colour_frame_is_rejected() -> None:
    result = assess_image_quality(flat((512, 512), (200, 30, 30)))
    assert result.accepted is False
    assert "NOT_A_PHOTO" in result.issues
    assert result.flatness == 1.0


def test_a_real_photo_is_not_flat() -> None:
    """Real data: median flatness 0.093, 95th percentile 0.391, max 0.668. A
    screenshot measures 0.997 and a document 0.999, so the separation is 0.32 of
    headroom — the cleanest in the gate."""
    result = assess_image_quality(photo())
    assert result.flatness is not None
    assert result.flatness < MAX_FLATNESS
    assert "NOT_A_PHOTO" not in result.issues


def test_a_blank_white_frame_is_rejected_for_two_independent_reasons() -> None:
    """Independent reasons matter: a fix to one threshold must not silently make
    the gate permissive. A white frame is clipped *and* flat."""
    result = assess_image_quality(flat((512, 512), (255, 255, 255)))
    assert result.accepted is False
    assert {"IMAGE_CLIPPED", "NOT_A_PHOTO"} <= set(result.issues)


def test_clipping_rejects_a_mostly_white_frame() -> None:
    result = assess_image_quality(flat((512, 512), (255, 255, 255)))
    assert result.clipped_fraction is not None
    assert result.clipped_fraction > MAX_CLIPPED_FRACTION


def test_a_photo_is_not_treated_as_clipped() -> None:
    """Real data: 95% of images have a clipped fraction of 0.379 or less, max
    0.665. The threshold of 0.80 leaves 0.135 of headroom — the narrowest margin
    in the gate, stated here so it cannot be quietly widened later."""
    result = assess_image_quality(photo())
    assert result.clipped_fraction is not None
    assert result.clipped_fraction < MAX_CLIPPED_FRACTION


# --- the skin signal that deliberately gates nothing ---------------------------


def test_skin_fraction_is_reported_but_never_decides_acceptance() -> None:
    """The measured reason it cannot be a gate.

    Over the real dataset a Chai–Ngan YCbCr floor rejects 11.4% of images, and
    the rejection rate by luminance quartile is 17 / 13 / 24 / 37 — the
    brightest quartile is rejected at more than twice the rate of the darkest.
    A gate whose rejection rate tracks how a person's skin photographs is not a
    quality gate.

    This test builds the strongest case for a skin rule — an image that is
    entirely outside the skin box and otherwise perfect — and asserts it is
    still accepted. If someone later adds a skin floor, this fails.
    """
    rng = random.Random(13)
    image = Image.new("RGB", (400, 400))
    pixels = image.load()
    for y in range(400):
        for x in range(400):
            # Blue-ish noise: outside the YCbCr skin box, but a real texture.
            pixels[x, y] = (
                rng.randint(20, 80),
                rng.randint(60, 140),
                rng.randint(160, 250),
            )
    result = assess_image_quality(_png(image))

    assert result.skin_fraction is not None
    assert result.skin_fraction < 0.05, "the fixture must be outside the skin box"
    assert result.accepted is True, result.issues


def test_skin_fraction_is_within_the_unit_interval() -> None:
    for image_bytes in (photo(), flat(), flat((512, 512), (255, 255, 255))):
        result = assess_image_quality(image_bytes)
        assert result.skin_fraction is not None
        assert 0.0 <= result.skin_fraction <= 1.0


# --- the capabilities that are deliberately absent -----------------------------


def test_no_face_detection_exists_anywhere_in_the_gate() -> None:
    """M3.1's roadmap line says "single face present". The gate does not do that,
    and this pins the absence.

    Two measured reasons. First, the training data is body-skin close-ups — arms,
    hands, nails, torso — and a frontal Haar cascade fires on 2.0% of a 400-image
    sample, every hit a false positive on skin texture. A "face must be present"
    rule would reject roughly 98% of the distribution the model was trained on.
    Second, a detector is the near neighbour of the capability the product
    principle forbids outright: no face recognition, no identity matching, no
    face-embedding storage.

    Pinned by reading the module rather than by behaviour, because a test that
    asserts "no face is required" would still pass if a detector were added and
    used to *reject* non-faces.
    """
    import inspect as python_inspect

    from ai.inference import quality as quality_module

    source = python_inspect.getsource(quality_module).lower()
    for forbidden in ("haarcascade", "cv2", "facenet", "dlib", "mediapipe", "insightface"):
        assert forbidden not in source, f"{forbidden} must not appear in the capture gate"

    # And no issue code may claim to have judged what the image depicts.
    result = assess_image_quality(flat())
    assert all("FACE" not in issue and "SKIN" not in issue for issue in result.issues)


def test_the_working_size_is_the_one_the_thresholds_were_measured_at() -> None:
    """If `WORK_SIZE` changes, every threshold in the module becomes wrong — they
    were measured at 256. This is a tripwire, not a style preference."""
    assert WORK_SIZE == 256


# --- the input contract -------------------------------------------------------


def test_bytes_that_are_not_an_image_raise_rather_than_being_assessed() -> None:
    with pytest.raises(ValueError, match="not a readable image"):
        assess_image_quality(b"this is definitely not a PNG")


def test_empty_bytes_raise() -> None:
    with pytest.raises(ValueError, match="not a readable image"):
        assess_image_quality(b"")


def test_a_truncated_png_raises() -> None:
    data = photo()
    with pytest.raises(ValueError, match="not a readable image"):
        assess_image_quality(data[: len(data) // 3])


def test_every_field_is_populated_for_an_accepted_photo() -> None:
    result = assess_image_quality(photo())
    assert result.accepted is True
    assert result.issues == []
    for field in ("width", "height", "brightness", "sharpness", "clipped_fraction", "flatness", "skin_fraction"):
        assert getattr(result, field) is not None, f"{field} was not measured"


def test_every_issue_code_is_one_the_client_can_act_on() -> None:
    """A code the UI cannot explain is a code the UI will print raw. The set is
    closed and each one names something the user can change."""
    known = {
        "IMAGE_TOO_SMALL",
        "IMAGE_BLURRY",
        "IMAGE_TOO_DARK",
        "IMAGE_TOO_BRIGHT",
        "IMAGE_CLIPPED",
        "NOT_A_PHOTO",
    }
    cases = [
        flat((512, 512), (255, 255, 255)),
        flat((512, 512), (0, 0, 0)),
        flat(),
        photo((64, 64)),
        _png(Image.new("RGB", (400, 400), (128, 128, 128)).filter(ImageFilter.GaussianBlur(6))),
    ]
    for image_bytes in cases:
        result = assess_image_quality(image_bytes)
        assert set(result.issues) <= known, f"unknown issue codes: {set(result.issues) - known}"
