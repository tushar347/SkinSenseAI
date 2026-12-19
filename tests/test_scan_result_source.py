"""Whether a model produced a scan's output, and what the UI is allowed to claim.

M3's rule is that nothing may present mock output as a real result. The subtle
version of that rule is the one this file pins: **`is_mock: false` does not mean
a real model answered.**

Three sources can answer a scan:

1. ``registry`` / ``env`` — a real predictor, which the release gate currently
   makes unreachable.
2. ``mock`` — ``DEV_MOCK_AI``, development only.
3. ``unavailable`` — a predictor pointed at a deliberately missing checkpoint.

Production requires ``DEV_MOCK_AI=false`` (`Settings.validate_runtime()` refuses
to start otherwise), so in production **every** scan takes path 3 and answers
``MODEL_UNAVAILABLE``. A quality-rejected scan never reaches a predictor at all.
Both carry ``mock: false``, because no mock was involved — and the report page
read that flag alone and printed "Approved model result." for a scan that no
model had produced. Reproduced before it was fixed, not inferred.

The fix is a derived field rather than a new column: `result_source` is computed
from the stored `status` and `is_mock`, so it cannot disagree with what was
recorded, and no migration is needed.
"""

from io import BytesIO

import pytest
from PIL import Image

from ai.inference import service as inference_service
from backend.app.core.config import get_settings

PASSWORD = "password123"


def _headers(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    test_client.put(
        "/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True}
    )
    return headers


def _image(size=(400, 400)) -> bytes:
    """A photo-shaped PNG the capture gate accepts.

    It used to be a flat grey square, which the old gate accepted — its blur
    metric could not fire at all. M3.1 fixed the metric, so a flat image is now
    correctly rejected as `IMAGE_BLURRY` and `NOT_A_PHOTO`, and every test that
    uploaded one was only ever reaching a predictor because the gate was
    broken. A deterministic noise field is used instead of a random one so the
    bytes are identical on every run.
    """
    import random

    rng = random.Random(2026)
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (
                rng.randint(60, 200),
                rng.randint(60, 200),
                rng.randint(60, 200),
            )
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _scan(test_client, headers, size=(400, 400)) -> dict:
    response = test_client.post(
        "/api/v1/skin/scan",
        headers=headers,
        files={"image": ("skin.png", _image(size), "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture()
def no_mock(monkeypatch):
    """The production configuration: no mock adapter, no approved artifact."""
    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    monkeypatch.setattr(inference_service, "_registry_active_model", lambda: None)
    inference_service.clear_predictor_cache()
    yield
    inference_service.clear_predictor_cache()


# --- the third state ----------------------------------------------------------


def test_a_model_unavailable_scan_is_not_presented_as_a_real_result(
    client, no_mock
) -> None:
    """The defect this field exists for.

    In production configuration every scan answers ``MODEL_UNAVAILABLE``. Before
    the fix the report page read `mock: false` and printed "Approved model
    result." — for a scan no model had produced.
    """
    test_client, _ = client
    headers = _headers(test_client, "unavailable@example.com")
    body = _scan(test_client, headers)

    assert body["status"] == "MODEL_UNAVAILABLE"
    # The flag is not wrong: nothing mock was involved. It is simply not the
    # fact a reader needs, which is why `result_source` exists beside it.
    assert body["mock"] is False
    assert body["result_source"] == "none"


def test_a_quality_rejected_scan_is_not_presented_as_a_real_result(client) -> None:
    """A rejected image never reaches a predictor, so nothing produced output."""
    test_client, _ = client
    headers = _headers(test_client, "rejected@example.com")
    body = _scan(test_client, headers, size=(32, 32))

    assert body["status"] == "QUALITY_REJECTED"
    assert body["mock"] is False
    assert body["result_source"] == "none"
    assert body["probabilities"] == {}


def test_a_rejected_scan_says_nothing_was_analysed(client) -> None:
    """The stored message is the report page's lede, directly above the fix hints.

    It used to advise "better lighting and focus" for every rejection. That is
    wrong advice for a screenshot, a too-small crop or a clipped frame, and once
    M3.1 put per-issue instructions underneath it, the page contradicted itself:
    a headline telling the reader to fix the lighting above a list saying the
    image is a screenshot.

    So the message states the one fact the issue codes do not carry — nothing was
    analysed, so there is no result to read — and leaves the advice to the hints,
    which are translated and are specific to what was measured.
    """
    test_client, _ = client
    headers = _headers(test_client, "message@example.com")
    body = _scan(test_client, headers, size=(32, 32))

    message = body["message"].lower()
    assert body["status"] == "QUALITY_REJECTED"
    assert "not analysed" in message, body["message"]
    # No advice here: the hints own it, and generic advice is what was wrong.
    for word in ("lighting", "focus", "blurry", "bright"):
        assert word not in message, f"{word!r} belongs in a per-issue hint, not the lede"


def test_a_mock_scan_is_reported_as_mock(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "mock@example.com")
    body = _scan(test_client, headers)

    assert body["mock"] is True
    assert body["result_source"] == "mock"


def test_the_field_is_present_on_every_scan_read(client) -> None:
    """The list and detail endpoints share `scan_response`, so both must carry it."""
    test_client, _ = client
    headers = _headers(test_client, "reads@example.com")
    created = _scan(test_client, headers)

    listed = test_client.get("/api/v1/skin/scans", headers=headers).json()
    detail = test_client.get(
        f"/api/v1/skin/scans/{created['scan_id']}", headers=headers
    ).json()
    assert listed[0]["result_source"] == created["result_source"]
    assert detail["result_source"] == created["result_source"]


def test_a_successful_model_scan_would_be_reported_as_a_model_result(
    client, monkeypatch
) -> None:
    """The positive case, driven through a stub rather than a real checkpoint.

    No artifact in this repository can pass the release gate, so a genuine
    ``SUCCESS`` is unreachable. Stubbing `predict` is the only way to assert that
    a real result still reports ``model`` — without it the field would be
    untested in the one direction that matters most.
    """
    from ai.inference.schemas import PredictionResult

    test_client, _ = client
    monkeypatch.setattr(
        "backend.app.api.routes.predict",
        lambda _bytes: PredictionResult(
            status="SUCCESS",
            model_version="0.0.1-test",
            is_mock=False,
            predicted_class="AD",
            scores={"AD": 0.91, "CD": 0.05},
            confidence_category="HIGH",
            message="The model produced a screening result.",
        ),
    )
    headers = _headers(test_client, "real@example.com")
    body = _scan(test_client, headers)

    assert body["status"] == "SUCCESS"
    assert body["mock"] is False
    assert body["result_source"] == "model"


def test_an_uncertain_model_scan_is_still_a_model_result(client, monkeypatch) -> None:
    """`UNCERTAIN` is a model answering "I cannot be sure" — not "nothing ran"."""
    from ai.inference.schemas import PredictionResult

    test_client, _ = client
    monkeypatch.setattr(
        "backend.app.api.routes.predict",
        lambda _bytes: PredictionResult(
            status="UNCERTAIN",
            model_version="0.0.1-test",
            is_mock=False,
            predicted_class=None,
            scores={"AD": 0.34, "CD": 0.31},
            confidence_category="LOW",
            message="The model could not produce a reliable screening result.",
        ),
    )
    headers = _headers(test_client, "uncertain@example.com")
    body = _scan(test_client, headers)

    assert body["status"] == "UNCERTAIN"
    assert body["result_source"] == "model"


def test_a_processing_error_is_not_presented_as_a_real_result(
    client, monkeypatch
) -> None:
    """A predictor that raised is a fourth way to produce no result."""
    from ai.inference.schemas import PredictionResult

    test_client, _ = client
    monkeypatch.setattr(
        "backend.app.api.routes.predict",
        lambda _bytes: PredictionResult(
            status="PROCESSING_ERROR",
            model_version="0.0.1-test",
            is_mock=False,
            confidence_category="LOW",
            message="The screening model could not process this image.",
        ),
    )
    headers = _headers(test_client, "error@example.com")
    body = _scan(test_client, headers)

    assert body["status"] == "PROCESSING_ERROR"
    assert body["result_source"] == "none"


# --- the field is derived, so it cannot drift ---------------------------------


def test_the_source_is_derived_from_what_was_recorded() -> None:
    """A column would be a second place to record the same fact, and could drift.

    Every status a predictor or the route can write maps to exactly one source,
    so the two cannot disagree — including a status added later, which this
    enumerates rather than assumes.
    """
    from backend.app.api.routes import MODEL_PRODUCED_STATUSES, result_source
    from backend.app.db.models import SkinScan

    def scan(status: str, is_mock: bool) -> SkinScan:
        return SkinScan(status=status, is_mock=is_mock, message="", model_version="v")

    assert result_source(scan("SUCCESS", False)) == "model"
    assert result_source(scan("UNCERTAIN", False)) == "model"
    for status in ("QUALITY_REJECTED", "MODEL_UNAVAILABLE", "PROCESSING_ERROR"):
        assert result_source(scan(status, False)) == "none"
    # `is_mock` wins, because a mock that somehow returned SUCCESS is still mock.
    assert result_source(scan("SUCCESS", True)) == "mock"

    # Every status `PredictionResult` can carry is classified, so a new one that
    # is neither in the produced set nor added to this test would be `none` —
    # which fails closed rather than claiming a real result.
    from ai.inference.schemas import PredictionResult

    declared = set(PredictionResult.model_fields["status"].annotation.__args__)
    assert declared == MODEL_PRODUCED_STATUSES | {
        "MODEL_UNAVAILABLE",
        "PROCESSING_ERROR",
    }


def test_the_response_schema_only_permits_the_three_sources() -> None:
    """The response field is a closed set, and that is what stops a typo.

    `result_source` is the field a page branches on to decide whether it may say
    "Approved model result." A bare `str` would let a misspelling — `"none "`,
    `"None"`, `"modeled"` — through validation and reach the page, where the
    comparison would silently fail and the reader would be shown the real-result
    line for a scan no model produced. Mutation-verified: widening this to `str`
    leaves every other test green, which is exactly why this one exists.
    """
    import pydantic
    from pydantic import ValidationError

    from backend.app.api.schemas import ScanResponse

    field = ScanResponse.model_fields["result_source"]
    allowed = set(field.annotation.__args__)
    assert allowed == {"model", "mock", "none"}

    base = {
        "scan_id": "s",
        "status": "MODEL_UNAVAILABLE",
        "quality": None,
        "message": "m",
        "model_version": "v",
        "mock": False,
        "safety_notice": "n",
        "created_at": "2026-12-19T00:00:00Z",
    }
    for value in ("model", "mock", "none"):
        assert ScanResponse(**base, result_source=value).result_source == value

    for wrong in ("None", "none ", "modeled", "", "MODEL"):
        with pytest.raises(ValidationError):
            ScanResponse(**base, result_source=wrong)
    assert pydantic.VERSION.startswith("2")
