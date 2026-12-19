"""`POST /api/v1/skin/concerns` — the HTTP surface, and what it must not do.

Four properties, and each one has a plausible version that is wrong:

**1. Nothing is persisted.** A concern list is a new category of personal data
about an identified person, so there is no row, no image, no audit row. Storing
it would create data with no deletion path, no export path and no retention rule;
M3.10 is where a stored history belongs, designed once. The test counts the tables
rather than trusting the route's own claim that it writes nothing, because a route
that "stores nothing" and one that stores something look identical from the
response.

**2. A quality rejection is a 200.** A blurry or too-small photo cannot support a
concern finding, so the response carries the gate's issue codes and the client
shows the same translated hints the report page uses. A 4xx would make the client
treat a retake instruction as an error.

**3. `result_source` travels, and `mock: false` is not the same as "a model
answered".** The scan route already learned this the expensive way: the report
page read `mock: false` and printed "Approved model result." for a scan no model
had produced. Here the field is passed straight through from the predictor, so a
rejected photo and an unavailable model both say `none`.

**4. A customer may call it, but not without consent.** Authenticated and not
role-gated — it reads only the bytes the caller uploaded — but it is processing a
photo of the caller's skin, so `SCAN_PROCESSING` consent is required for the same
reason the scan route requires it. Gating one while leaving the other open would
make the consent meaningless.

Two properties are specific to this capability and have no analogue in the
skin-type endpoint:

**5. The response cannot carry a status meaning "no concerns".** The schema's
`status` is a closed `Literal` of five values and none of them reads as "clear".
An empty `concerns` list with `UNCERTAIN` is what a photo that supported no
confident answer produces, and it is not a finding about the person's skin.

**6. The response cannot carry a condition code.** `concerns` is
`list[ConcernCode]`, not `list[str]`, so a SkinDisNet diagnosis cannot travel
through this endpoint even if the loader were ever relaxed. The HTTP schema is a
second object from the domain model and both have to be closed.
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
ENDPOINT = "/api/v1/skin/concerns"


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


def test_a_customer_may_check_concerns_in_a_photo_they_uploaded(client) -> None:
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

    A concern check is processing a photo of the caller's skin — the same purpose
    the scan route gates on. Gating one while leaving the other open would make
    the consent meaningless, and the failure would be a 200 with a list of
    concerns for a user who refused the purpose.
    """
    test_client, _ = client
    headers = _headers(test_client, "no-consent@example.com", consent=False)
    response = _upload(test_client, headers)

    assert response.status_code == 403
    assert "SCAN_PROCESSING" in response.json()["error"]["message"]


def test_the_concern_bucket_is_separate_from_the_other_two_photo_buckets(client) -> None:
    """Exhausting a scan or a skin-type allowance must not refuse a concern check.

    Three photo capabilities with three different costs. Sharing one bucket would
    mean a user who has used their scan allowance is refused a concern question
    for a reason that has nothing to do with it, and vice versa.

    The property is the bucket **name**, not the numbers: two capabilities may
    legitimately land on the same limit and window and still need separate
    counters, so this exhausts the other two buckets for this exact user and
    asserts this one still answers.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "buckets@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    for bucket in ("skin_scan", "skin_type_classify"):
        limit, _window = ratelimit.LIMITS[bucket]
        with pytest.raises(HTTPException) as refused:
            for _ in range(limit + 1):
                ratelimit.check(bucket, f"user:{user_id}")
        assert refused.value.status_code == 429

    assert _upload(test_client, headers).status_code == 200


def test_the_concern_check_is_rate_limited(client) -> None:
    """The bucket is not decorative.

    Nothing else here asserts that the limiter is consulted at all: a route that
    dropped the `rate_limit_check` call would leave every other test in this file
    green while putting an unbounded endpoint behind them. The bucket is exhausted
    for this exact user, and then the endpoint is called for real.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "limited@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    limit, _window = ratelimit.LIMITS["skin_concerns_detect"]
    with pytest.raises(HTTPException) as refused:
        for _ in range(limit + 1):
            ratelimit.check("skin_concerns_detect", f"user:{user_id}")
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
    cannot support a concern finding. The response carries the issue codes so the
    client can show the same translated hints the report page uses; a 4xx would
    make the client treat a retake instruction as a failure.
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

    Returning a result here would let a caller read "no concern could be
    identified" for a photo that never reached a model, which is a different
    fact — and for this capability the difference is the whole point, because an
    abstention on a photo that was never analysed reads as a finding about skin.
    The predictor is replaced with one that fails the test if it is called at all.
    """

    def explode(_bytes: bytes):
        raise AssertionError("the predictor ran for a rejected photo")

    monkeypatch.setattr(
        "backend.app.api.concerns.detect_concerns", explode, raising=True
    )

    test_client, _ = client
    headers = _headers(test_client, "rejected-no-predictor@example.com")
    body = _upload(test_client, headers, data=_photo(size=(32, 32))).json()

    assert body["status"] == "QUALITY_REJECTED"
    assert body["result_source"] == "none"
    assert body["concerns"] == []
    assert body["concern_labels"] == []
    assert body["scores"] == {}


def test_a_rejected_photo_says_nothing_was_analysed(client) -> None:
    """The message states the one fact the issue codes do not carry.

    It leaves the advice to the translated hints, exactly as the scan route and
    the skin-type route do, so the three cannot contradict each other. The scan
    route learned this the expensive way: its message used to advise "better
    lighting and focus" for every rejection, directly above a hint list saying the
    image was a screenshot.
    """
    test_client, _ = client
    headers = _headers(test_client, "rejected-message@example.com")
    body = _upload(test_client, headers, data=_photo(size=(32, 32))).json()

    message = body["message"].lower()
    assert "not analysed" in message, body["message"]
    for word in ("lighting", "focus", "blurry", "bright"):
        assert word not in message, f"{word!r} belongs in a per-issue hint, not the lede"


# --- what the answer is allowed to claim --------------------------------------


def test_a_mock_answer_names_no_concern_and_says_it_is_not_a_measurement(client) -> None:
    """The default development answer, end to end.

    `UNCERTAIN` plus `result_source: mock` plus uniform scores over the eight
    concern codes, all below the per-label floor, so the list is empty. A mock
    returning a confident "Acne" would read as a measurement, and everything
    downstream — suitability, recommendations, routines — would consume it as
    one.
    """
    from ai.inference.concerns import ANSWERABLE_CODES, ConcernUncertainty

    test_client, _ = client
    headers = _headers(test_client, "mock@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "UNCERTAIN"
    assert body["result_source"] == "mock"
    assert body["concerns"] == []
    assert body["concern_labels"] == []
    assert body["confidence_category"] == "LOW"
    assert set(body["scores"]) == set(ANSWERABLE_CODES)
    assert max(body["scores"].values()) < ConcernUncertainty().minimum_label_score
    assert "not a measurement" in body["message"]


def test_an_empty_concern_list_is_never_presented_as_clear_skin(client) -> None:
    """The property that makes this capability different from skin type.

    A photograph that shows no visible acne does not mean the person has none. So
    an empty list must travel with a status and a message that say the photo did
    not support a confident answer either way — and the status must not be one a
    client could read as "clear".

    This asserts the shape of the answer rather than the exact text, so a wording
    change does not fail it while a meaning change does.
    """
    test_client, _ = client
    headers = _headers(test_client, "empty@example.com")
    body = _upload(test_client, headers).json()

    assert body["concerns"] == []
    assert body["status"] in ("UNCERTAIN", "MODEL_UNAVAILABLE", "PROCESSING_ERROR")
    assert body["status"] != "SUCCESS"
    for word in ("clear", "healthy", "no concerns", "none detected"):
        assert word not in body["message"].lower(), (
            f"{word!r} would turn an absence of evidence into a finding"
        )


def test_an_unavailable_model_is_not_presented_as_a_result(client, monkeypatch) -> None:
    """The production answer.

    `validate_runtime()` refuses to start with `DEV_MOCK_AI=true` outside
    development, so in production there is no mock to resolve to and no artifact
    that can pass the gate. The response says `none`, never `mock`, and the
    caller has no way to read a result out of it.
    """
    from ai.inference import concerns_service
    from backend.app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "dev_mock_ai", False)
    monkeypatch.setattr(concerns_service, "registry_active_model", lambda _name: None)
    concerns_service.clear_concern_cache()

    test_client, _ = client
    headers = _headers(test_client, "unavailable@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "MODEL_UNAVAILABLE"
    assert body["result_source"] == "none"
    assert body["concerns"] == []
    assert body["scores"] == {}


def test_a_real_result_would_report_model(client, monkeypatch) -> None:
    """The positive case, driven through a stub.

    No artifact in this repository can pass the release gate, so a genuine
    `SUCCESS` is unreachable. Stubbing the predictor is the only way to assert
    that a real result still reports `model` — without it the field would be
    untested in the direction that matters most.

    Two concerns are named from scores that do not sum to 1, which is what a
    sigmoid head produces and what a softmax head could not.
    """
    from ai.inference.concerns import ConcernResult

    monkeypatch.setattr(
        "backend.app.api.concerns.detect_concerns",
        lambda _bytes: ConcernResult(
            status="SUCCESS",
            result_source="model",
            model_version="0.0.1-test",
            concerns=["ACNE", "REDNESS"],
            scores={"ACNE": 0.91, "REDNESS": 0.62, "PORES": 0.10},
            confidence_category="HIGH",
            message="The model identified the visible concerns listed below.",
        ),
    )

    test_client, _ = client
    headers = _headers(test_client, "real@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "SUCCESS"
    assert body["result_source"] == "model"
    assert body["concerns"] == ["ACNE", "REDNESS"]
    # The labels come from the map on disk, so a label change is one edit there.
    assert body["concern_labels"] == ["Acne and breakouts", "Redness"]
    assert body["model_version"] == "0.0.1-test"


def test_the_labels_come_from_the_map_on_disk_not_from_the_predictor(
    client, monkeypatch
) -> None:
    """A label is a translation of a code, and the code is the contract.

    The predictor returns codes; the route resolves them against
    `config/concern_map.json`. If the route built labels itself, a concern added
    to the predictor and not to the map would either raise a `KeyError` at request
    time or, worse, ship a raw uppercase code into a user-facing string.
    """
    from ai.inference.concerns import ConcernResult

    monkeypatch.setattr(
        "backend.app.api.concerns.detect_concerns",
        lambda _bytes: ConcernResult(
            status="SUCCESS",
            result_source="model",
            model_version="0.0.1-test",
            concerns=["DARK_CIRCLES", "TEXTURE"],
            scores={"DARK_CIRCLES": 0.80, "TEXTURE": 0.55},
            confidence_category="MODERATE",
            message="The model identified the visible concerns listed below.",
        ),
    )

    test_client, _ = client
    headers = _headers(test_client, "labels@example.com")
    body = _upload(test_client, headers).json()

    assert body["concern_labels"] == ["Dark circles", "Uneven texture"]


def test_a_model_that_names_nothing_is_uncertain_not_clear(client, monkeypatch) -> None:
    """`UNCERTAIN` is a model answering "I cannot name one" — not "your skin is clear".

    The stub uses the real `NO_CONCERN_MESSAGE` rather than a paraphrase, because
    the assertion below is about the message the user would actually be shown: a
    message that did not distinguish "the model had no opinion" from "every label
    was weak" would tell a reader the model looked and found nothing.
    """
    from ai.inference.concerns import NO_CONCERN_MESSAGE, ConcernResult

    monkeypatch.setattr(
        "backend.app.api.concerns.detect_concerns",
        lambda _bytes: ConcernResult(
            status="UNCERTAIN",
            result_source="model",
            model_version="0.0.1-test",
            scores={"ACNE": 0.31, "REDNESS": 0.30, "PORES": 0.20},
            confidence_category="LOW",
            message=NO_CONCERN_MESSAGE,
        ),
    )

    test_client, _ = client
    headers = _headers(test_client, "uncertain@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "UNCERTAIN"
    assert body["result_source"] == "model"
    assert body["concerns"] == []
    assert "not the same as finding none" in body["message"]


def test_the_response_schema_cannot_carry_a_condition_code(client) -> None:
    """The HTTP response, not just the domain model.

    `ConcernResult` already makes a condition code unproducible, but the response
    schema is a second object and a bare `list[str]` there would let a future
    change carry a diagnosis to a client even while the predictor could not
    produce it. The route copies fields through, so both must be closed.
    """
    from pydantic import ValidationError

    from backend.app.api.concerns import ConcernResponse

    base = {
        "status": "SUCCESS",
        "result_source": "model",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for code in ("ACNE", "PIGMENTATION", "REDNESS", "DARK_CIRCLES", "WRINKLES", "PORES", "TEXTURE", "DRYNESS"):
        assert ConcernResponse(**base, concerns=[code]).concerns == [code]

    # The six SkinDisNet condition codes, plus shapes a bare list would accept.
    for wrong in ("AD", "CD", "EC", "SC", "SD", "TC", "acne", "Acne", "ACNE ", ""):
        with pytest.raises(ValidationError):
            ConcernResponse(**base, concerns=[wrong])


def test_the_response_schema_cannot_carry_a_clear_status(client) -> None:
    """The five statuses the endpoint may return, and nothing that reads as "clear".

    A client that branched on a status named `NONE_DETECTED` would print a
    clear-skin line for a photo that supported no confident answer either way.
    The `Literal` is what stops that, so this asserts the type rather than the
    route's behaviour.
    """
    from pydantic import ValidationError

    from backend.app.api.concerns import ConcernResponse

    base = {
        "result_source": "none",
        "accepted": False,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for status in (
        "SUCCESS",
        "UNCERTAIN",
        "MODEL_UNAVAILABLE",
        "PROCESSING_ERROR",
        "QUALITY_REJECTED",
    ):
        assert ConcernResponse(**base, status=status).status == status

    for wrong in (
        "NONE_DETECTED",
        "NO_CONCERNS",
        "CLEAR",
        "HEALTHY",
        "NORMAL",
        "success",
        "SUCCESS ",
        "",
    ):
        with pytest.raises(ValidationError):
            ConcernResponse(**base, status=wrong)


def test_the_response_schema_rejects_an_unknown_field(client) -> None:
    """`extra="forbid"`, so a typo in the route is a failure rather than a silent drop.

    Without it a field written `concern_labels` but read as `concernLabels` would
    be dropped from the response and the page would fall back to the raw code — an
    ugly result that no test would notice.
    """
    from pydantic import ValidationError

    from backend.app.api.concerns import ConcernResponse

    base = {
        "status": "UNCERTAIN",
        "result_source": "mock",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    assert ConcernResponse(**base).concerns == []
    with pytest.raises(ValidationError):
        ConcernResponse(**base, concernLabels=["Acne"])


def test_the_response_cannot_carry_an_unknown_source(client) -> None:
    """`result_source` is the field a page branches on, so it is a closed set.

    A bare `str` would let a misspelling through validation and the comparison on
    the page would silently fail — showing the real-result line for an answer no
    model produced.
    """
    from pydantic import ValidationError

    from backend.app.api.concerns import ConcernResponse

    base = {
        "status": "UNCERTAIN",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for source in ("model", "mock", "none"):
        assert ConcernResponse(**base, result_source=source).result_source == source
    for wrong in ("None", "none ", "modeled", "", "MODEL"):
        with pytest.raises(ValidationError):
            ConcernResponse(**base, result_source=wrong)


def test_the_response_cannot_carry_an_unknown_confidence_category(client) -> None:
    from pydantic import ValidationError

    from backend.app.api.concerns import ConcernResponse

    base = {
        "status": "UNCERTAIN",
        "result_source": "mock",
        "accepted": True,
        "message": "m",
        "model_version": "v",
        "safety_notice": "n",
    }
    for category in ("LOW", "MODERATE", "HIGH"):
        assert (
            ConcernResponse(**base, confidence_category=category).confidence_category
            == category
        )
    for wrong in ("MEDIUM", "high", "HIGH ", ""):
        with pytest.raises(ValidationError):
            ConcernResponse(**base, confidence_category=wrong)


def test_the_safety_notice_is_always_present(client) -> None:
    """A concern list is an observation, and the response says so every time.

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


def test_a_concern_check_writes_no_row_at_all(client) -> None:
    """Counted in the database, not taken on the route's word.

    A route that stores nothing and one that stores something look identical from
    the response. This counts the tables a concern check could plausibly write —
    the scan, its image, its prediction, and the audit log — before and after a
    call, and asserts none of them moved.

    The audit log is in the list deliberately: an audit row naming a user beside a
    list of concerns about their skin is health-adjacent data about an identified
    person, kept for no requirement. Nothing changed state, so nothing is audited.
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


def test_a_rejected_concern_check_also_writes_no_row(client) -> None:
    """A rejection is not a record either.

    It is the same capability answering "this photo cannot tell us anything", and
    storing it would create rows for the photos that were never analysed.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "nothing-stored-rejected@example.com")

    with session_factory() as db:
        before = db.scalar(select(func.count()).select_from(SkinScan))

    assert _upload(test_client, headers, data=_photo(size=(32, 32))).status_code == 200

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(SkinScan)) == before


def test_there_is_no_read_endpoint_for_past_concern_checks(client) -> None:
    """The cost of not storing: a user cannot look back at a past answer.

    That is a real cost and it is the reason this is a decision rather than an
    omission — M3.10 (progress tracking) is where a stored history belongs, and it
    should be designed once with its retention rule. So the route table must not
    grow a `GET` beside this `POST` without that decision being revisited.
    """
    from fastapi.routing import APIRoute

    from backend.app.main import app

    paths = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/skin/concerns")
    }
    assert paths == {"/api/v1/skin/concerns"}
