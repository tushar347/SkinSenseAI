"""The lighting estimator: what it measures, and the three things it must not do.

Five properties, each with a plausible version that is wrong:

**1. No skin tone is inferred, anywhere.** `ai/inference/lighting.py` records
four measurements that make tone inference from a photograph dishonest here — a
one-stop exposure shift changes the ITA band for 75.6% of real images, grey-world
correction raises that to 88.6%, between-image ITA variation is only 1.40× the
within-image variation, and no dataset in this repository has both images and
tone labels. The absence is pinned by reading the module source, for the reason
`tests/test_quality.py` pins the absence of a face detector: a test asserting "no
tone is returned" would still pass if an estimator were added and used somewhere
else.

**2. The statistics are gain-invariant, and that is the design.** A global
multiplicative gain is photometrically the same operation as a darker skin tone
under the same light, so an absolute-level statistic cannot separate them —
`luma_mean` reads a tone/exposure change 3.8× more than a real lighting change,
and correlates with skin coverage at r = −0.386. The two shipped statistics are
ratios, so a gain cancels. This is asserted on real numbers rather than asserted
in principle.

**3. The band is a property of the photograph.** Every message says so, and none
of them describes the person. The `UNEVEN` band covers about two thirds of the
real dataset because a close-up of skin under one lamp is rarely evenly lit — a
message calling that "poorly lit" would turn a population quantile into a
criticism of the reader's photography.

**4. The band is not claimed to be independent of skin coverage.** It is not:
chi2 = 185.58 on 6 degrees of freedom over 1,195 real images, with
`HIGHLY_UNEVEN` ranging 0.013 → 0.279 across skin-coverage quartiles. The
relationship is an inverted U, which a correlation of r = −0.09 cannot see. The
module documents that rather than hiding it, and this file pins the docstring
that says so, because a future reader who saw only the correlation would
reasonably conclude the band is a safe grouping variable for `per_lighting`.

**5. `per_lighting` stays empty.** Grouping by a band whose tone-independence
cannot be tested would build the defect M3.5 exists to catch: a lighting
breakdown that is a skin-tone breakdown wearing a different label.
"""

from __future__ import annotations

import inspect as python_inspect
import random
from io import BytesIO

import pytest
from PIL import Image

from ai.inference import lighting as lighting_module
from ai.inference.lighting import (
    EVEN_TONAL_SPREAD,
    EVEN_UNEVENNESS,
    GRID,
    HIGHLY_UNEVEN_TONAL_SPREAD,
    HIGHLY_UNEVEN_UNEVENNESS,
    MIN_PIXELS,
    WORK_SIZE,
    LightingResult,
    _band,
    _block_means,
    _percentile,
    _statistics,
    estimate_lighting,
)


def _png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def even_photo(size=(400, 400), seed: int = 2026) -> bytes:
    """A deterministic noise field: the cheapest thing that reads as a photograph.

    The capture gate accepts it, and its block means are almost identical, so it
    lands in `EVEN`. Independent per-pixel noise has no spatial structure to
    produce a gradient from.
    """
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


def ramped_photo(size=(400, 400), seed: int = 7, floor: float = 0.35) -> bytes:
    """A photo with a horizontal illumination ramp — a window on one side.

    Deliberately **not** a flat image with a dark band, because the capture gate
    rejects flat frames and the estimator would never see it. The ramp multiplies
    per-pixel noise, so the frame stays photo-shaped while the blocks diverge.
    """
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    pixels = image.load()
    width = size[0]
    for y in range(size[1]):
        for x in range(width):
            factor = 1.0 - (1.0 - floor) * x / (width - 1)
            pixels[x, y] = tuple(int(rng.randint(60, 200) * factor) for _ in range(3))
    return _png(image)


def _image(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data)).convert("RGB")


def _gain(data: bytes, factor: float) -> bytes:
    """A global multiplicative gain — one stop under, or a darker tone at the same light."""
    return _png(_image(data).point(lambda value: min(255, int(value * factor))))


# --- the rule, driven without an image ---------------------------------------


@pytest.mark.parametrize(
    "unevenness,tonal_spread,expected",
    [
        (0.10, 0.20, "EVEN"),
        # Exactly at the cut is EVEN, not UNEVEN: the cut is a quantile of a
        # measured distribution, so "at or below" is the boundary that keeps the
        # EVEN share at the 25th percentile it was measured at.
        (EVEN_UNEVENNESS, EVEN_TONAL_SPREAD, "EVEN"),
        (EVEN_UNEVENNESS + 0.01, EVEN_TONAL_SPREAD, "UNEVEN"),
        (EVEN_UNEVENNESS, EVEN_TONAL_SPREAD + 0.01, "UNEVEN"),
        (0.60, 0.90, "UNEVEN"),
        # HIGHLY_UNEVEN fires on either statistic alone. A frame can be spatially
        # uniform and still carry a very wide tonal range — a shadow falling
        # across a flat wall — and requiring both would call that even.
        (HIGHLY_UNEVEN_UNEVENNESS, 0.10, "HIGHLY_UNEVEN"),
        (0.10, HIGHLY_UNEVEN_TONAL_SPREAD, "HIGHLY_UNEVEN"),
        (HIGHLY_UNEVEN_UNEVENNESS, HIGHLY_UNEVEN_TONAL_SPREAD, "HIGHLY_UNEVEN"),
        # ...and the cut is inclusive, for the same reason the EVEN cut is.
        (HIGHLY_UNEVEN_UNEVENNESS - 0.01, HIGHLY_UNEVEN_TONAL_SPREAD - 0.01, "UNEVEN"),
    ],
)
def test_the_band_rule(unevenness: float, tonal_spread: float, expected: str) -> None:
    assert _band(unevenness, tonal_spread) == expected


def test_the_band_rule_is_a_module_level_function() -> None:
    """The decision is reachable without constructing an image.

    `_abstains` and `_detected` are module-level for the same reason in the
    skin-type and concern modules: a rule that decides what a reader is told
    must be testable directly, so the rule and the measurement cannot drift
    apart. Here the rule *is* reachable in production — there is no artifact to
    refuse — so this is a consistency check rather than a rescue, and it exists
    to stop the four capabilities from diverging in shape.
    """
    assert callable(_band)
    assert _band.__module__ == "ai.inference.lighting"


def test_the_thresholds_are_ordered_and_non_overlapping() -> None:
    """A p90 cut below a p25 cut would make `EVEN` and `HIGHLY_UNEVEN` overlap.

    Nothing else catches this: `_band` checks `HIGHLY_UNEVEN` first, so an
    inverted pair would silently make `EVEN` unreachable rather than raising.
    """
    assert EVEN_UNEVENNESS < HIGHLY_UNEVEN_UNEVENNESS
    assert EVEN_TONAL_SPREAD < HIGHLY_UNEVEN_TONAL_SPREAD


def test_the_two_band_branches_can_never_both_fire() -> None:
    """Why the order of the two checks in `_band` carries no behaviour.

    A mutation swapping the `HIGHLY_UNEVEN` and `EVEN` checks survives the whole
    suite, and that is correct rather than a gap: the two conditions are
    unsatisfiable together, so whichever runs first decides nothing. `EVEN`
    requires both statistics at or below their p25 cuts; `HIGHLY_UNEVEN` fires on
    either statistic at or above its p90 cut. With `EVEN_* < HIGHLY_*` on both
    axes — asserted above — no input satisfies both.

    This is stated as a test rather than left as a comment because the property is
    what makes `_band` safe to read: a future edit that moved a cut so the ranges
    overlapped would make the order load-bearing, and the surviving mutation
    would then be a genuine hole. Pinning the disjointness here means such an
    edit fails this test instead of quietly making a previously-harmless reorder
    change what a reader is told.
    """
    for unevenness, tonal_spread in (
        (0.0, 0.0),
        (EVEN_UNEVENNESS, EVEN_TONAL_SPREAD),
        (HIGHLY_UNEVEN_UNEVENNESS, HIGHLY_UNEVEN_TONAL_SPREAD),
        (EVEN_UNEVENNESS, HIGHLY_UNEVEN_TONAL_SPREAD),
        (HIGHLY_UNEVEN_UNEVENNESS, EVEN_TONAL_SPREAD),
        (0.5, 0.9),
        (5.0, 5.0),
    ):
        highly_uneven = (
            unevenness >= HIGHLY_UNEVEN_UNEVENNESS
            or tonal_spread >= HIGHLY_UNEVEN_TONAL_SPREAD
        )
        even = unevenness <= EVEN_UNEVENNESS and tonal_spread <= EVEN_TONAL_SPREAD
        assert not (highly_uneven and even), (
            f"({unevenness}, {tonal_spread}) satisfies both branches, so the order "
            f"of the checks in _band would change the answer"
        )


def test_the_thresholds_are_the_measured_population_quantiles() -> None:
    """Pinned as numbers, not as "whatever the module says".

    `EVEN_*` are the 25th percentile and `HIGHLY_UNEVEN_*` the 90th of the two
    statistics over 1,198 gate-accepted real images. A reader who changed them
    without re-measuring would change what the band means while every
    behavioural test here still passed, because the tests are written against the
    constants.
    """
    assert EVEN_UNEVENNESS == 0.35
    assert HIGHLY_UNEVEN_UNEVENNESS == 1.01
    assert EVEN_TONAL_SPREAD == 0.53
    assert HIGHLY_UNEVEN_TONAL_SPREAD == 1.81


def test_the_grid_and_working_size_are_the_ones_the_thresholds_were_measured_at() -> None:
    """Tripwires, not style preferences.

    The block partition and the working size are part of the statistic. A 5x5
    grid would see smaller blocks and measure a different quantity; a 512-pixel
    working copy would change every percentile. Either change invalidates the
    four thresholds above, and nothing else would notice.
    """
    assert GRID == 3
    assert WORK_SIZE == 256


# --- gain invariance, on real numbers ----------------------------------------


def test_a_global_gain_does_not_change_the_band() -> None:
    """The property the whole design exists for.

    A 0.6 global gain is photometrically the same operation as a darker skin tone
    under the same light. A statistic that moved here would be reading the person
    rather than the photograph — `luma_mean` reads this change 3.8× more than it
    reads a real lighting change.
    """
    data = ramped_photo()
    bright = estimate_lighting(data)
    dark = estimate_lighting(_gain(data, 0.6))

    assert bright.band == dark.band
    # The statistics themselves move by well under a tenth of the gap between the
    # EVEN and HIGHLY_UNEVEN cuts. Measured: 0.6522 -> 0.6575.
    assert abs((dark.unevenness or 0) - (bright.unevenness or 0)) < 0.05
    assert abs((dark.tonal_spread or 0) - (bright.tonal_spread or 0)) < 0.10


def test_an_illumination_ramp_does_change_the_band() -> None:
    """The other half: the statistic has to respond to real uneven light.

    A statistic that ignored light as well as gain would be measuring nothing.
    """
    assert estimate_lighting(even_photo()).band == "EVEN"
    assert estimate_lighting(ramped_photo()).band != "EVEN"


def test_the_two_statistics_are_ratios_not_absolute_levels() -> None:
    """A pure-black frame has a mean of 0, which must not raise.

    The divisor is floored at 1.0 rather than at 0.0: a ratio with a zero
    denominator is undefined rather than "infinitely uneven". Such a frame is
    refused by the capture gate long before it reaches the estimator, so this
    only decides what an impossible input returns.
    """
    result = estimate_lighting(_png(Image.new("RGB", (400, 400), (0, 0, 0))))
    assert result.measured is True
    assert result.unevenness is not None and result.tonal_spread is not None


def _graded_grey(width: int = 9, height: int = 6) -> Image.Image:
    """A non-square frame whose value depends on **both** axes.

    `10 * x + y`, so a block partition that transposes rows and columns, or that
    shrinks a cell by one pixel, produces different means. A square frame cannot
    tell those apart — the transposed partition of a square frame is the same
    partition — and every fixture above is square, so nothing else here would
    notice either change.
    """
    image = Image.new("L", (width, height))
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            pixels[x, y] = 10 * x + y
    return image


def test_the_block_partition_is_exactly_the_declared_grid() -> None:
    """The nine cell means, against a hand-computed answer.

    `GRID == 3` is asserted elsewhere, but a constant says nothing about how the
    cells are cut. Swapping the row and column index, or dropping the last pixel
    of each cell, leaves `GRID` at 3 and changes what the statistic measures —
    and the thresholds were cut at one particular partition.
    """
    image = _graded_grey()
    width, height = image.size
    expected = []
    for row in range(GRID):
        for column in range(GRID):
            box = (
                column * width // GRID,
                row * height // GRID,
                (column + 1) * width // GRID,
                (row + 1) * height // GRID,
            )
            values = [
                10 * x + y
                for y in range(box[1], box[3])
                for x in range(box[0], box[2])
            ]
            expected.append(sum(values) / len(values))

    assert _block_means(image) == pytest.approx(expected)
    # A transposed partition of this frame is a different partition.
    transposed = [expected[row * GRID + column] for column in range(GRID) for row in range(GRID)]
    assert _block_means(image) != pytest.approx(transposed)


def test_the_statistics_match_an_independent_recomputation() -> None:
    """Both ratios, recomputed here without calling the module's helpers.

    `_statistics` is four lines of arithmetic and every threshold in the module
    was cut at what it produces. A mutation that divided `unevenness` by the
    median instead of the mean, or `tonal_spread` by the mean instead of the
    median, moves both numbers by about 1.5% — far too little for a band to
    change on any fixture in this file, so no band-level test would catch it.
    This recomputes both from the raw pixels and compares.
    """
    image = _graded_grey()
    histogram = image.histogram()
    total = sum(histogram)
    mean = sum(value * count for value, count in enumerate(histogram)) / total

    def quantile(q: float) -> float:
        target = q * total
        running = 0
        for value, count in enumerate(histogram):
            running += count
            if running >= target:
                return float(value)
        return float(len(histogram) - 1)

    blocks = _block_means(image)
    expected = (
        (max(blocks) - min(blocks)) / max(mean, 1.0),
        (quantile(0.95) - quantile(0.05)) / max(quantile(0.50), 1.0),
    )

    assert _statistics(image) == pytest.approx(expected)
    # And the two divisors are genuinely different on this frame, so the test
    # above is not passing because the mutation would be a no-op.
    assert max(mean, 1.0) != max(quantile(0.50), 1.0)


def test_the_percentile_is_inclusive_at_its_target() -> None:
    """`running >= target`, not `running > target`.

    A two-pixel histogram at quantile 0.5 has a target of exactly 1.0, so the
    answer is the lower value. With `>` it would be the upper one. Every fixture
    in this file has a histogram far larger than that, where the two agree, so
    nothing else distinguishes them — and a percentile that is one grey level
    off at the boundary is a percentile measured differently from the one the
    thresholds were cut at.
    """
    assert _percentile([1, 1], 0.5) == 0.0
    assert _percentile([19, 1], 0.95) == 0.0
    # The degenerate cases the guard exists for.
    assert _percentile([0, 0, 0], 0.5) == 0.0
    assert _percentile([0, 5], 1.0) == 1.0


def test_the_statistics_are_computed_over_the_whole_frame() -> None:
    """Not over the Chai–Ngan skin mask, and that was measured.

    The mask's rejection rate by luminance quartile is 0.027 / 0.093 / 0.080 /
    0.320 and it correlates with whole-frame luminance at r = −0.507. Restricting
    these two statistics to it was measured directly: gain invariance collapses
    from 28.1× to 2.43× and the unmeasurable rate climbs from 7.0% in the darkest
    quartile to 18.5% in the brightest.
    """
    source = python_inspect.getsource(lighting_module)
    for forbidden in ("YCbCr", "skin_mask", "_SKIN_CB", "_SKIN_CR", "ImageChops"):
        assert forbidden not in source, f"{forbidden} must not appear in the lighting estimator"


# --- what it must never do ---------------------------------------------------


def _code_without_docstrings(module) -> str:
    """The module's source with every docstring removed.

    `ast.unparse` on a tree whose docstrings have been dropped gives the code
    alone, so a word that appears only in the prose explaining the refusal does
    not count as the module computing it. A first draft tried to strip the
    docstring by string replacement and did not match — the source is indented
    and the retrieved docstring is not — so it silently fell back to checking the
    prose and failed on the word "Fitzpatrick" in the roadmap line quoted in the
    docstring.
    """
    import ast

    tree = ast.parse(python_inspect.getsource(module))
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def test_no_skin_tone_is_inferred_anywhere_in_the_module() -> None:
    """The absence, pinned by reading the code rather than by behaviour.

    A test asserting "the response carries no tone" would still pass if an
    estimator were added and used by a different caller. This is the same
    technique `tests/test_quality.py::test_no_face_detection_exists_anywhere_in_the_gate`
    uses, and for the same reason: the product principle forbids the neighbouring
    capability, not just this one route.

    The check is on **code**, not prose — the module docstring explains the
    refusal at length and quotes the roadmap's "Fitzpatrick-style" verbatim, so a
    plain substring search over the source would fail on the explanation of why
    the thing is absent.
    """
    body = _code_without_docstrings(lighting_module).lower()

    for forbidden in ("fitzpatrick", "skin_tone", "complexion", "melanin", "undertone", "shade"):
        assert forbidden not in body, f"{forbidden} must not be computed by the lighting module"

    # `ita` is too short to search for as a substring — it would match inside
    # words like `capital` — so the individual-tone-angle computation is checked
    # by the identifiers it would need rather than by the acronym.
    for forbidden in ("individual_tone_angle", "arctan", "atan2", "degrees("):
        assert forbidden not in body, f"{forbidden} must not appear in the lighting module"


def test_the_module_converts_only_to_greyscale_and_rgb() -> None:
    """ITA is defined on CIELAB, so an estimator would need a LAB conversion.

    `test_the_statistics_are_computed_over_the_whole_frame` already refuses the
    YCbCr skin mask. This refuses the other half of a classical tone estimator:
    the colour-space conversion ITA needs. Together they close both routes by
    which a tone estimate could appear here.

    The check is on the conversion **target**, not on the method name. A first
    draft refused every `.convert(...)` call and failed on `convert("L")` and
    `convert("RGB")`, which are the two the statistics actually need — greyscale
    for the histogram, RGB to normalise the input. Refusing the method would
    have meant removing the capability rather than the capability's neighbour.
    """
    import ast

    tree = ast.parse(python_inspect.getsource(lighting_module))
    targets: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "convert"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            targets.add(node.args[0].value.upper())

    assert targets <= {"RGB", "L"}, (
        f"the lighting module converts to {sorted(targets)}; a tone estimator needs "
        "LAB or YCbCr and neither may appear here"
    )


def test_the_result_carries_no_field_describing_the_person() -> None:
    """The domain model is closed, so a tone field cannot be added by a caller."""
    assert set(LightingResult.model_fields) == {
        "measured",
        "band",
        "unevenness",
        "tonal_spread",
        "message",
    }


def test_the_messages_describe_the_photograph_and_never_the_person() -> None:
    """Every band message says what it describes and what it does not.

    `UNEVEN` covers about two thirds of the real dataset. A message calling that
    "poorly lit" would turn a population quantile into a criticism of the
    reader's photography, and a message attributing anything to their skin would
    be the claim this capability exists to avoid.

    The messages **do** contain the words "your skin", and that is the point:
    they say the band is *not* about it. So the assertion is not that the phrase
    is absent — a first draft asserted exactly that and failed on the disclaimer
    — but that every occurrence is a disclaimer, and that no claim-shaped
    phrasing appears.
    """
    disclaimers = ("not your skin", "nothing about your skin", "not a statement about your skin")
    # Phrasings that would make the reader's skin the subject of a finding.
    claims = (
        "your skin is",
        "your skin has",
        "your skin looks",
        "your skin appears",
        "your face",
        "your complexion",
    )

    for band, data in (
        ("EVEN", even_photo()),
        ("UNEVEN", ramped_photo()),
        ("HIGHLY_UNEVEN", ramped_photo(floor=0.08)),
    ):
        result = estimate_lighting(data)
        assert result.band == band, f"fixture for {band} produced {result.band}"
        message = result.message.lower()

        assert "photo" in message, f"{band}: the message must name what it describes"
        assert any(phrase in message for phrase in disclaimers), (
            f"{band}: the message must say the band is not about the reader's skin"
        )
        for claim in claims:
            assert claim not in message, f"{band}: {claim!r} makes the skin the subject"
        # Never a judgement of the photograph's quality either.
        for forbidden in ("poorly", "bad photo", "healthy", "unhealthy"):
            assert forbidden not in message, f"{band}: {forbidden}"


def test_each_band_carries_its_own_message_and_not_another_bands() -> None:
    """The band-to-message mapping, which the loop above cannot see.

    The message test walks three bands and checks each message's *shape*, but a
    message's shape is the same for all three — so a `_message` switch that
    returned `MESSAGE_EVEN` for `HIGHLY_UNEVEN` would pass it, and would tell a
    reader whose photo is strongly uneven that "brightness varies little across
    the frame". That is the opposite of what was measured, delivered in a
    sentence that sounds like a finding.

    The three messages are therefore asserted to be distinct, and each band's
    message to be the one that belongs to it. `MESSAGE_UNEVEN` is the default
    branch, so it is the one that can drift silently; the other two are named
    constants compared by identity.
    """
    expected = {
        "EVEN": lighting_module.MESSAGE_EVEN,
        "UNEVEN": lighting_module.MESSAGE_UNEVEN,
        "HIGHLY_UNEVEN": lighting_module.MESSAGE_HIGHLY_UNEVEN,
    }
    # Three bands must not share a message, or a mapping error would be
    # invisible to the comparison below.
    assert len(set(expected.values())) == 3, "each band needs its own message"

    for band, data in (
        ("EVEN", even_photo()),
        ("UNEVEN", ramped_photo()),
        ("HIGHLY_UNEVEN", ramped_photo(floor=0.08)),
    ):
        result = estimate_lighting(data)
        assert result.band == band, f"fixture for {band} produced {result.band}"
        assert result.message == expected[band], (
            f"{band} was given the wrong message: {result.message!r}"
        )

    # And the switch itself, driven without an image.
    assert lighting_module._message("EVEN") == lighting_module.MESSAGE_EVEN
    assert lighting_module._message("UNEVEN") == lighting_module.MESSAGE_UNEVEN
    assert lighting_module._message("HIGHLY_UNEVEN") == lighting_module.MESSAGE_HIGHLY_UNEVEN


def test_the_unmeasured_message_says_no_band_exists() -> None:
    """The one message that must not read as a result.

    `MESSAGE_NOT_MEASURED` is the only message that is returned rather than
    selected by `_message`, so no band-level test reaches it, and the loop above
    never sees it because no fixture produces an unmeasured frame. A version
    saying "the band is EVEN" would tell a reader of a photo that could not be
    measured that their lighting is fine — a measurement that does not exist,
    delivered as a finding.
    """
    message = lighting_module.MESSAGE_NOT_MEASURED.lower()

    assert "no lighting band" in message, "the message must say there is no band"
    assert "too small" in message, "and why there is not one"
    # It must not name any band, or a reader would infer one.
    for band in ("even", "uneven", "highly uneven"):
        assert band not in message, f"{band!r} must not appear in the not-measured message"


def test_an_unmeasured_frame_carries_no_band_rather_than_a_default() -> None:
    """A default would read as a measurement.

    The guard exists for a future caller passing something degenerate; a 256x256
    working copy always clears `MIN_PIXELS`.
    """
    assert MIN_PIXELS == 16
    result = LightingResult(measured=False, message=lighting_module.MESSAGE_NOT_MEASURED)
    assert result.band is None
    assert result.unevenness is None


# --- the input contract ------------------------------------------------------


def test_bytes_that_are_not_an_image_raise_rather_than_being_measured() -> None:
    """A caller-input error, not a result. The route turns it into a 400."""
    with pytest.raises(ValueError, match="not a readable image"):
        estimate_lighting(b"this is definitely not a PNG")


def test_empty_bytes_raise() -> None:
    with pytest.raises(ValueError, match="not a readable image"):
        estimate_lighting(b"")


def test_a_truncated_png_raises() -> None:
    data = even_photo()
    with pytest.raises(ValueError, match="not a readable image"):
        estimate_lighting(data[: len(data) // 3])


# --- honesty about what this is ----------------------------------------------


def test_the_module_states_that_the_band_is_not_independent_of_skin_coverage() -> None:
    """A reader who saw only the correlation would reasonably get this wrong.

    The measured relationship is an inverted U (chi2 = 185.58, df = 6, over 1,195
    real images; `HIGHLY_UNEVEN` ranging 0.013 to 0.279 across skin-coverage
    quartiles), which a Pearson coefficient of r = −0.09 cannot see. This pins
    that the module says so, because the failure mode is a future reader
    concluding the band is a safe grouping variable for `per_lighting`.
    """
    docstring = python_inspect.getdoc(lighting_module) or ""
    assert "185.58" in docstring, "the contingency-table result must stay in the docstring"
    assert "inverted U" in docstring, "the shape of the relationship must stay in the docstring"
    assert "not independent" in docstring.lower()
    # The figure alone is not the finding: it recurs in the correlation table's
    # caption, so a mutation that replaced the sentence carrying the degrees of
    # freedom left "185.58" present and this test green. The claim is the whole
    # expression — the statistic, its value, and the degrees of freedom that make
    # it significant.
    assert "chi2 = 185.58 on 6 degrees of freedom" in docstring, (
        "the contingency-table result must be stated in full, not just its number"
    )


def test_the_module_states_that_it_cannot_serve_fairness_evaluation() -> None:
    """M3.5 asks for this estimator "for fairness evaluation". It cannot.

    The one property a grouping variable needs — independence from skin tone —
    is unverifiable in this repository, because no dataset here has both images
    and tone labels. Shipping a band and grouping by it would build a
    `per_lighting` breakdown that is a skin-tone breakdown wearing a different
    label, which is the defect M3.5 exists to catch.
    """
    docstring = python_inspect.getdoc(lighting_module) or ""
    lowered = docstring.lower()
    assert "per_lighting" in docstring
    assert "unverifiable" in lowered
    assert "cannot serve" in lowered or "cannot be a fairness grouping variable" in lowered


def test_the_module_records_why_skin_tone_is_refused() -> None:
    """Four measured reasons, and they must not be quietly dropped.

    The numbers are the refusal. Without them the next reader sees an absent
    capability and reasonably assumes it is an omission, which is exactly how a
    skin-tone estimator gets added later without anyone re-measuring.
    """
    docstring = python_inspect.getdoc(lighting_module) or ""
    for figure in ("75.6%", "88.6%", "1.40", "13,680"):
        assert figure in docstring, f"{figure} must stay in the docstring"
    # The quantifier is the claim, and it is what a reader would act on. "Empty
    # on some rows" would leave room for a usable subset and reopen training a
    # tone model; "empty on all 13,680" is the fact that closes it. The bare
    # figure above cannot tell the two apart, because 13,680 also names the row
    # count elsewhere in the docstring.
    assert "empty on all 13,680 SkinDisNet rows" in docstring, (
        "the refusal depends on every row being unlabelled, not merely some"
    )


def test_the_service_explains_why_it_has_no_registry_and_no_mock() -> None:
    """The other three capabilities resolve a model and refuse when it cannot serve.

    None of that applies to a capability that computes a statistic. The absence
    has to be written down, or the next reader assumes the resolution was
    forgotten — and a mock added here would replace a real answer with a fake
    one, which is the substitution the other three refuse.
    """
    from ai.inference import lighting_service

    docstring = python_inspect.getdoc(lighting_service) or ""
    lowered = docstring.lower()
    for phrase in ("no artifact", "no registry", "no mock", "environment-variable"):
        assert phrase in lowered, f"the service must record the absence of {phrase}"
    assert lighting_service.CAPABILITY_NAME == "Lighting estimator"
    # Two of the four absences were asserted only as a bare substring, and
    # "environment-variable" survives a sentence that has been weakened to
    # "there may be an environment-variable path" — the phrase is still there.
    # The claim is the whole bullet: these are declared absences, not hedges.
    for bullet in (
        "* **There is no artifact.**",
        "* **There is no environment-variable path.**",
    ):
        assert bullet in docstring, f"the absence must be stated flatly: {bullet}"


def test_the_service_delegates_rather_than_caching() -> None:
    """There is no artifact identity to key a cache on.

    A cache keyed on nothing would outlive a code change to the statistics and
    serve a stale band, which is worse than recomputing two cheap ratios.
    """
    from ai.inference import lighting_service

    assert not hasattr(lighting_service, "_cache")
    assert lighting_service.measure_lighting(even_photo()) == estimate_lighting(even_photo())
