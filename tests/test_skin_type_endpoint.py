"""`POST /api/v1/skin/type` — the HTTP surface, and what it must not do.

Four properties, and each one has a plausible version that is wrong:

**1. Nothing is persisted.** A skin-type guess is not a screening record, so
there is no row, no image, no audit row. Storing it would create a category of
personal data with no deletion path, no export path and no retention rule; M3.10
is where a stored history belongs, designed once. The test below counts the
tables rather than trusting the code's own claim that it writes nothing, because
a route that "stores nothing" and one that stores something look identical from
the response.

**2. A quality rejection is a 200.** A blurry or too-small photo cannot support
a skin-type answer, so the response carries the gate's issue codes and the client
shows the same translated hints the report page uses. A 4xx would make the client
treat a retake instruction as an error.

**3. `result_source` travels, and `mock: false` is not the same as "a model
answered".** The scan route already learned this the expensive way: the report
page read `mock: false` and printed "Approved model result." for a scan no model
had produced. Here the field is passed straight through from the predictor, so
a rejected photo and an unavailable model both say `none`.

**4. A customer may call it, but not without consent.** Authenticated and not
role-gated — it reads only the bytes the caller uploaded — but it is processing a
photo of the caller's skin, so `SCAN_PROCESSING` consent is required for the same
reason the scan route requires it. Gating one while leaving the other open would
make the consent meaningless.
"""

from __future__ import annotations

import random
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import func, select

from backend.app.db.models import AuditLog, ScanImage, SkinPrediction, SkinScan

PASSWORD = "password123"
ENDPOINT = "/api/v1/skin/type"


def _headers(test_client, email: str, consent: bool = True) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    if consent:
        granted = test_client.put(
            "/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True}
        )
        assert granted.status_code == 200, granted.text
    return headers


def _photo(size=(400, 400)) -> bytes:
    """A photo-shaped PNG the capture gate accepts.

    A deterministic noise field, for the reason `test_scan_result_source.py`
    records: a flat grey square used to pass the gate because its blur metric
    could not fire at all, so every test uploading one was only reaching a
    predictor because the gate was broken. M3.1 fixed the metric.
    """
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


def _upload(test_client, headers, data: bytes | None = None, filename: str = "skin.png"):
    return test_client.post(
        ENDPOINT,
        headers=headers,
        files={"image": (filename, data if data is not None else _photo(), "image/png")},
    )


# --- access -------------------------------------------------------------------


def test_a_customer_may_classify_a_photo_they_uploaded(client) -> None:
    """Not role-gated, and deliberately so.

    The route reads nothing but the caller's own bytes and touches no other
    account, so there is no privileged capability here for a role to protect.
    `tests/test_rbac.py` declares it in `AUTHENTICATED_ROUTES` for exactly that
    reason; this asserts the route is reachable rather than that it is refused.
    """
    test_client, _ = client
    headers = _headers(test_client, "allowed@example.com")
    response = _upload(test_client, headers)

    assert response.status_code == 200, response.text
    assert response.json()["accepted"] is True


def test_an_anonymous_caller_is_refused(client) -> None:
    test_client, _ = client
    response = test_client.post(
        ENDPOINT, files={"image": ("skin.png", _photo(), "image/png")}
    )
    assert response.status_code == 401


def test_scan_processing_consent_is_required(client) -> None:
    """Consent, not a role, is what gates this.

    A classification is processing a photo of the caller's skin — the same
    purpose the scan route gates on. Gating one while leaving the other open
    would make the consent meaningless, and the failure would be a 200 with a
    skin-type answer for a user who refused the purpose.
    """
    test_client, _ = client
    headers = _headers(test_client, "no-consent@example.com", consent=False)
    response = _upload(test_client, headers)

    assert response.status_code == 403
    assert "SCAN_PROCESSING" in response.json()["error"]["message"]


def test_the_classification_bucket_is_separate_from_the_scan_bucket(client) -> None:
    """Exhausting a scan allowance must not refuse a skin-type question.

    They are different capabilities with different costs. Sharing one bucket
    would mean a user who has used their scan allowance is refused a skin-type
    question for a reason that has nothing to do with it, and vice versa.

    The property is the bucket **name**, not the numbers: two capabilities may
    legitimately land on the same limit and window and still need separate
    counters, so this exhausts one bucket for this exact user and asserts the
    other still answers.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "buckets@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    limit, _window = ratelimit.LIMITS["skin_scan"]
    with pytest.raises(HTTPException) as refused:
        for _ in range(limit + 1):
            ratelimit.check("skin_scan", f"user:{user_id}")
    assert refused.value.status_code == 429

    assert _upload(test_client, headers).status_code == 200


def test_the_classification_is_rate_limited(client) -> None:
    """The bucket is not decorative.

    Nothing else here asserts that the limiter is consulted at all: a route that
    dropped the `rate_limit_check` call would leave every other test in this file
    green while putting an unbounded endpoint behind them. The bucket is
    exhausted for this exact user, and then the endpoint is called for real.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "limited@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    limit, _window = ratelimit.LIMITS["skin_type_classify"]
    with pytest.raises(HTTPException) as refused:
        for _ in range(limit + 1):
            ratelimit.check("skin_type_classify", f"user:{user_id}")
    assert refused.value.status_code == 429

    assert _upload(test_client, headers).status_code == 429


# --- validation ---------------------------------------------------------------


def test_a_non_image_upload_is_rejected(client) -> None:
    """The declared content type is a claim, not evidence.

    The route sniffs magic bytes, so a file renamed to `.png` is refused rather
    than decoded.
    """
    test_client, _ = client
    headers = _headers(test_client, "not-an-image@example.com")
    response = _upload(test_client, headers, data=b"this is definitely not a png")

    assert response.status_code == 400
    assert "JPEG, PNG, or WebP" in response.json()["error"]["message"]


def test_an_upload_over_the_size_limit_is_rejected(client, monkeypatch) -> None:
    """413 before anything is read into a predictor.

    The route reads at most `max_upload_bytes + 1`, so an oversized upload is
    refused on its length rather than by decoding a file it has already accepted
    into memory.
    """
    from backend.app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_bytes", 64)

    test_client, _ = client
    headers = _headers(test_client, "too-big@example.com")
    response = _upload(test_client, headers, data=_photo())

    assert response.status_code == 413
    assert "size limit" in response.json()["error"]["message"]


def test_a_missing_file_is_rejected(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "no-file@example.com")
    response = test_client.post(ENDPOINT, headers=headers)
    assert response.status_code == 422


# --- the capture gate ---------------------------------------------------------


def test_a_rejected_photo_is_a_200_carrying_the_issue_codes(client) -> None:
    """A retake instruction is not an error.

    The same gate M3.1 built, for the same reason: a blurry or too-small photo
    cannot support a skin-type answer. The response carries the issue codes so
    the client can show the same translated fix hints the report page uses; a 4xx
    would make the client treat a retake instruction as a failure.
    """
    test_client, _ = client
    headers = _headers(test_client, "rejected@example.com")
    body = _upload(test_client, headers, data=_photo(size=(32, 32))).json()

    assert body["status"] == "QUALITY_REJECTED"
    assert body["accepted"] is False
    assert body["issues"], "a rejection must say why"
    assert "IMAGE_TOO_SMALL" in body["issues"]
    assert body["quality"]["accepted"] is False


def test_a_rejected_photo_never_reaches_a_predictor(client, monkeypatch) -> None:
    """No result, not even an abstention.

    Returning a result here would let a caller read "the model was not sure" for
    a photo that never reached a model, which is a different fact. The predictor
    is replaced with one that fails the test if it is called at all.
    """

    def explode(_bytes: bytes):
        raise AssertionError("the predictor ran for a rejected photo")

    monkeypatch.setattr(
        "backend.app.api.skin_type.classify_skin_type", explode, raising=True
    )

    test_client, _ = client
    headers = _headers(test_client, "rejected-no-predictor@example.com")
    body = _upload(test_client, headers, data=_photo(size=(32, 32))).json()

    assert body["status"] == "QUALITY_REJECTED"
    assert body["result_source"] == "none"
    assert body["predicted_class"] is None
    assert body["scores"] == {}


def test_a_rejected_photo_says_nothing_was_analysed(client) -> None:
    """The message states the one fact the issue codes do not carry.

    It leaves the advice to the translated hints, exactly as the scan route
    does, so the two cannot contradict each other. The scan route learned this
    the expensive way: its message used to advise "better lighting and focus" for
    every rejection, directly above a hint list saying the image was a
    screenshot.
    """
    test_client, _ = client
    headers = _headers(test_client, "rejected-message@example.com")
    body = _upload(test_client, headers, data=_photo(size=(32, 32))).json()

    message = body["message"].lower()
    assert "not analysed" in message, body["message"]
    for word in ("lighting", "focus", "blurry", "bright"):
        assert word not in message, f"{word!r} belongs in a per-issue hint, not the lede"


# --- what the answer is allowed to claim --------------------------------------


def test_a_mock_answer_abstains_and_says_it_is_not_a_measurement(client) -> None:
    """The default development answer, end to end.

    `UNCERTAIN` plus `result_source: mock` plus uniform scores over the four
    photograph-answerable codes. A mock returning a confident "Oily" would read
    as a measurement, and everything downstream — suitability, recommendations,
    routines — would consume it as one.
    """
    from ai.inference.skin_type import ANSWERABLE_CODES

    test_client, _ = client
    headers = _headers(test_client, "mock@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "UNCERTAIN"
    assert body["result_source"] == "mock"
    assert body["predicted_class"] is None
    assert body["predicted_class_label"] is None
    assert body["confidence_category"] == "LOW"
    assert set(body["scores"]) == set(ANSWERABLE_CODES)
    assert "not a measurement" in body["message"]


def test_a_mock_answer_can_never_carry_sensitive(client) -> None:
    """Structural, not conventional.

    `SENSITIVE` is absent from the response schema's `Literal`, from
    `ANSWERABLE_CODES`, and from the scores the mock returns. Sensitivity is a
    history of reactions and a photograph shows none of it.
    """
    test_client, _ = client
    headers = _headers(test_client, "no-sensitive@example.com")
    body = _upload(test_client, headers).json()

    assert "SENSITIVE" not in body["scores"]
    assert body["predicted_class"] != "SENSITIVE"


def test_an_unavailable_model_is_not_presented_as_a_result(client, monkeypatch) -> None:
    """The production answer.

    `validate_runtime()` refuses to start with `DEV_MOCK_AI=true` outside
    development, so in production there is no mock to resolve to and no artifact
    that can pass the gate. The response says `none`, never `mock`, and the
    caller has no way to read a result out of it.
    """
    from ai.inference import skin_type_service
    from backend.app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    monkeypatch.setattr(skin_type_service, "registry_active_model", lambda _name: None)
    skin_type_service.clear_skin_type_cache()

    test_client, _ = client
    headers = _headers(test_client, "unavailable@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "MODEL_UNAVAILABLE"
    assert body["result_source"] == "none"
    assert body["predicted_class"] is None
    assert body["scores"] == {}


def test_a_real_result_would_report_model(client, monkeypatch) -> None:
    """The positive case, driven through a stub.

    No artifact in this repository can pass the release gate, so a genuine
    `SUCCESS` is unreachable. Stubbing the predictor is the only way to assert
    that a real result still reports `model` — without it the field would be
    untested in the direction that matters most.
    """
    from ai.inference.skin_type import SkinTypeResult

    monkeypatch.setattr(
        "backend.app.api.skin_type.classify_skin_type",
        lambda _bytes: SkinTypeResult(
            status="SUCCESS",
            result_source="model",
            model_version="0.0.1-test",
            predicted_class="OILY",
            scores={"OILY": 0.91, "DRY": 0.03, "COMBINATION": 0.03, "NORMAL": 0.03},
            confidence_category="HIGH",
            message="The model produced a skin-type result.",
        ),
    )

    test_client, _ = client
    headers = _headers(test_client, "real@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "SUCCESS"
    assert body["result_source"] == "model"
    assert body["predicted_class"] == "OILY"
    # The label comes from the map on disk, so a label change is one edit there.
    assert body["predicted_class_label"] == "Oily"


def test_a_model_that_abstains_is_still_a_model_result(client, monkeypatch) -> None:
    """`UNCERTAIN` is a model answering "I cannot be sure" — not "nothing ran".

    The stub uses the real `ABSTAIN_MESSAGE` rather than a paraphrase, because
    the assertion below is about the message the user would actually be shown:
    an abstention that did not name the questionnaire would leave the reader with
    nothing to do.
    """
    from ai.inference.skin_type import ABSTAIN_MESSAGE, SkinTypeResult

    monkeypatch.setattr(
        "backend.app.api.skin_type.classify_skin_type",
        lambda _bytes: SkinTypeResult(
            status="UNCERTAIN",
            result_source="model",
            model_version="0.0.1-test",
            scores={"OILY": 0.34, "DRY": 0.31, "COMBINATION": 0.20, "NORMAL": 0.15},
            confidence_category="LOW",
            message=ABSTAIN_MESSAGE,
        ),
    )

    test_client, _ = client
    headers = _headers(test_client, "uncertain@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "UNCERTAIN"
    assert body["result_source"] == "model"
    assert body["predicted_class"] is None
    assert "questionnaire" in body["message"]


def test_the_response_schema_cannot_carry_sensitive(client) -> None:
    """The HTTP response, not just the domain model.

    `SkinTypeResult` already makes `SENSITIVE` unproducible, but the response
    schema is a second object and a `str` there would let a future change carry
    the label to a client even while the predictor could not produce it. The
    route builds its response by copying fields through, so the two must both be
    closed.
    """
    from pydantic import ValidationError

    from backend.app.api.skin_type import SkinTypeResponse

    base = {
        "status": "SUCCESS",
        "result_source": "model",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for code in ("OILY", "DRY", "COMBINATION", "NORMAL"):
        assert SkinTypeResponse(**base, predicted_class=code).predicted_class == code

    for wrong in ("SENSITIVE", "oily", "Oily", "", "NORMAL "):
        with pytest.raises(ValidationError):
            SkinTypeResponse(**base, predicted_class=wrong)


def test_the_response_schema_rejects_an_unknown_field(client) -> None:
    """`extra="forbid"`, so a typo in the route is a failure rather than a silent drop.

    Without it a field written `predicted_class_label` but read as
    `predictedClassLabel` would be dropped from the response and the page would
    fall back to the raw code — an ugly result that no test would notice.
    """
    from pydantic import ValidationError

    from backend.app.api.skin_type import SkinTypeResponse

    base = {
        "status": "UNCERTAIN",
        "result_source": "mock",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    assert SkinTypeResponse(**base).predicted_class is None
    with pytest.raises(ValidationError):
        SkinTypeResponse(**base, predictedClass="OILY")


def test_the_response_cannot_carry_an_unknown_status_or_source(client) -> None:
    """The response fields are closed sets, and that is what stops a typo.

    `result_source` is the field a page branches on to decide whether it may say
    "Approved model result." A bare `str` would let a misspelling through
    validation, and the comparison on the page would silently fail — showing the
    real-result line for an answer no model produced.
    """
    from pydantic import ValidationError

    from backend.app.api.skin_type import SkinTypeResponse

    base = {
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for source in ("model", "mock", "none"):
        assert (
            SkinTypeResponse(**base, status="UNCERTAIN", result_source=source).result_source
            == source
        )
    for wrong in ("None", "none ", "modeled", "", "MODEL"):
        with pytest.raises(ValidationError):
            SkinTypeResponse(**base, status="UNCERTAIN", result_source=wrong)

    for wrong in ("UNKNOWN", "SUCCESS ", "mocked"):
        with pytest.raises(ValidationError):
            SkinTypeResponse(**base, status=wrong, result_source="none")


def test_the_safety_notice_is_always_present(client) -> None:
    """A skin-type answer is an estimate, and the response says so every time.

    Including on a rejection and on an unavailable model: a notice that appeared
    only beside a result would teach a reader that its absence means a stronger
    claim than it does.
    """
    test_client, _ = client
    headers = _headers(test_client, "notice@example.com")

    for data in (_photo(), _photo(size=(32, 32))):
        body = _upload(test_client, headers, data=data).json()
        assert "not a medical diagnosis" in body["safety_notice"]


# --- nothing is persisted -----------------------------------------------------


def test_a_classification_writes_no_row_at_all(client) -> None:
    """Counted in the database, not taken on the route's word.

    A route that stores nothing and one that stores something look identical
    from the response. This counts the tables a classification could plausibly
    write — the scan, its image, its prediction, and the audit log — before and
    after a call, and asserts none of them moved.

    The audit log is in the list deliberately: an audit row naming a user beside
    a skin-type inference is health-adjacent data about an identified person,
    kept for no requirement. Nothing changed state, so nothing is audited.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "nothing-stored@example.com")

    def counts() -> dict[str, int]:
        with session_factory() as db:
            return {
                "scans": db.scalar(select(func.count()).select_from(SkinScan)),
                "images": db.scalar(select(func.count()).select_from(ScanImage)),
                "predictions": db.scalar(select(func.count()).select_from(SkinPrediction)),
                "audit": db.scalar(select(func.count()).select_from(AuditLog)),
            }

    before = counts()
    assert _upload(test_client, headers).status_code == 200
    assert counts() == before


def test_a_rejected_classification_also_writes_no_row(client) -> None:
    """A rejection is not a record either.

    It is the same capability answering "this photo cannot tell us anything",
    and storing it would create rows for the photos that were never analysed.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "nothing-stored-rejected@example.com")

    with session_factory() as db:
        before = db.scalar(select(func.count()).select_from(SkinScan))

    assert _upload(test_client, headers, data=_photo(size=(32, 32))).status_code == 200

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(SkinScan)) == before


def test_there_is_no_read_endpoint_for_past_classifications(client) -> None:
    """The cost of not storing: a user cannot look back at a past answer.

    That is a real cost and it is the reason this is a decision rather than an
    omission — M3.10 (progress tracking) is where a stored history belongs, and
    it should be designed once with its retention rule. So the route table must
    not grow a `GET` beside this `POST` without that decision being revisited.
    """
    from fastapi.routing import APIRoute

    from backend.app.main import app

    paths = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/skin")
    }
    assert "/api/v1/skin/type" in paths
    assert not any(path.startswith("/api/v1/skin/type") and path != "/api/v1/skin/type" for path in paths)
