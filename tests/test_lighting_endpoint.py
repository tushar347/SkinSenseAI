"""`POST /api/v1/skin/lighting` — the HTTP surface, and what it must not do.

Four properties shared with the other three photo endpoints, and each has a
plausible version that is wrong:

**1. Nothing is persisted.** No row, no image, no audit row. A lighting band is a
new category of data about an identified person's photograph, with no deletion
path, no export path and no retention rule yet; M3.10 is where a stored history
belongs, designed once. The test counts the tables rather than trusting the
route's own claim, because a route that "stores nothing" and one that stores
something look identical from the response.

**2. A quality rejection is a 200.** A blurry or too-small photo cannot support a
measurement, so the response carries the gate's issue codes and the client shows
the same translated hints the report page uses. A 4xx would make the client treat
a retake instruction as an error.

**3. No estimator runs on a rejected photo.** Returning a band for a photo that
was never measured would let a caller read a result that does not exist.

**4. A customer may call it, but not without consent.** Authenticated and not
role-gated — it reads only the bytes the caller uploaded — but it is processing a
photo of the caller's skin, so `SCAN_PROCESSING` consent is required for the same
reason the scan route requires it.

Three properties specific to this capability:

**5. The response carries no skin-tone field.** Not an empty one, not a `null` one
— the field does not exist, and `extra="forbid"` means a future caller cannot
add one silently. This is the rule whose violation would be a claim about
somebody's skin rather than a bug, so it is structural in the schema as well as
in the estimator.

**6. There is no `result_source`.** The other three photo endpoints carry one to
distinguish a measurement from a development mock and from an unavailable model.
None of those states exists here: there is no model and no mock. Inventing a
`model` value for a statistic would be a claim.

**7. The band is a property of the photograph.** Every message says so.
"""

from __future__ import annotations

import random
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import func, select

from backend.app.api.lighting import SAFETY_NOTICE, LightingResponse
from backend.app.db.models import AuditLog, ScanImage, SkinPrediction, SkinScan

PASSWORD = "password123"
ENDPOINT = "/api/v1/skin/lighting"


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


def test_a_customer_may_measure_lighting_in_a_photo_they_uploaded(client) -> None:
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

    Measuring a photo is processing a photo of the caller's skin — the same
    purpose the scan route gates on. Gating one while leaving the other open
    would make the consent meaningless, and the failure would be a 200 carrying a
    result for a user who refused the purpose.
    """
    test_client, _ = client
    headers = _headers(test_client, "no-consent@example.com", consent=False)
    response = _upload(test_client, headers)
    assert response.status_code == 403
    assert "SCAN_PROCESSING" in response.json()["error"]["message"]


def test_the_lighting_bucket_is_separate_from_the_other_three_photo_buckets(client) -> None:
    """A user who has used their scan allowance must not be refused this.

    It is the fourth photo capability and the only one that runs no model at all,
    so it is the cheapest of the four to serve. Sharing a bucket with any of the
    other three would refuse a lighting measurement for a reason that has nothing
    to do with it.

    The buckets are exhausted **for this user**, keyed the way the route keys
    them — `user:<id>`, not the bearer token. A first draft keyed them on the
    `Authorization` header, which the route never uses, so it exhausted four
    buckets that nothing reads and proved nothing.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "buckets@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    for bucket in ("skin_scan", "skin_type_classify", "skin_concerns_detect"):
        limit, _window = ratelimit.LIMITS[bucket]
        with pytest.raises(HTTPException) as refused:
            for _ in range(limit + 1):
                ratelimit.check(bucket, f"user:{user_id}")
        assert refused.value.status_code == 429

    assert _upload(test_client, headers).status_code == 200


def test_the_lighting_check_is_rate_limited(client) -> None:
    """The bucket is not decorative.

    Nothing else here asserts the limiter is consulted at all: a route that
    dropped the `rate_limit_check` call would leave every other test in this
    file green while putting an unbounded endpoint behind them.
    """
    from backend.app.api import ratelimit

    test_client, _ = client
    headers = _headers(test_client, "limit@example.com")
    user_id = test_client.get("/api/v1/auth/me", headers=headers).json()["id"]
    limit, _window = ratelimit.LIMITS["skin_lighting_estimate"]

    with pytest.raises(HTTPException) as refused:
        for _ in range(limit + 1):
            ratelimit.check("skin_lighting_estimate", f"user:{user_id}")
    assert refused.value.status_code == 429

    assert _upload(test_client, headers).status_code == 429


# --- validation --------------------------------------------------------------


def test_a_non_image_upload_is_rejected(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "not-an-image@example.com")
    response = _upload(test_client, headers, b"this is definitely not a PNG")
    assert response.status_code == 400


def test_the_magic_byte_check_answers_400_and_not_a_downstream_failure(client) -> None:
    """The `sniff_image` guard is what makes this a caller-input error.

    Dropping it leaves the bytes to fail later, and *which* later is the point:
    the size check passes, the gate raises `ValueError` and the route turns that
    into a 400 too — so a status code alone would still read 400 and the test
    above would stay green. What distinguishes the two is the message: the guard
    names the accepted formats, and the gate names an unreadable image. A caller
    told "not a readable image" when they uploaded a text file is being told
    their file is corrupt rather than of the wrong type.

    The bytes must also not have reached the estimator, which a 400 with the
    gate's message would not prove.
    """
    test_client, _ = client
    headers = _headers(test_client, "magic-bytes@example.com")
    response = _upload(test_client, headers, b"this is definitely not a PNG")

    assert response.status_code == 400
    message = response.json()["error"]["message"]
    assert "JPEG, PNG, or WebP" in message, (
        f"the magic-byte guard must be the check that refused this, got: {message!r}"
    )
    assert "not a readable image" not in message, (
        "this must not be the capture gate's own refusal — that is a later check"
    )


def test_an_upload_over_the_size_limit_is_rejected(client) -> None:
    from backend.app.core.config import get_settings

    test_client, _ = client
    headers = _headers(test_client, "too-big@example.com")
    oversized = b"\x89PNG\r\n\x1a\n" + b"\x00" * (get_settings().max_upload_bytes + 1)
    response = _upload(test_client, headers, oversized)
    assert response.status_code == 413


def test_a_missing_file_is_rejected(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "no-file@example.com")
    assert test_client.post(ENDPOINT, headers=headers).status_code == 422


def test_bytes_that_pass_the_magic_byte_check_but_are_not_an_image_are_a_400(client) -> None:
    """The two checks are not the same check.

    `sniff_image` reads the first eight bytes, so a truncated PNG passes it and
    then fails to decode. If that failure were not caught, the route would raise
    out of the handler and answer 500 for a caller-input error — a client cannot
    act on a 500. This is the path the magic-byte test cannot reach, because the
    bytes it uploads fail at the earlier check.
    """
    test_client, _ = client
    headers = _headers(test_client, "truncated@example.com")
    truncated = _photo()[: len(_photo()) // 3]

    response = _upload(test_client, headers, truncated)
    assert response.status_code == 400
    assert "not a readable image" in response.json()["error"]["message"]


# --- the capture gate --------------------------------------------------------


def _rejected_photo() -> bytes:
    """A flat frame: rejected by the gate, and measurably so."""
    output = BytesIO()
    Image.new("RGB", (512, 512), (128, 128, 128)).save(output, format="PNG")
    return output.getvalue()


def test_a_rejected_photo_is_a_200_carrying_the_issue_codes(client) -> None:
    """Not a 4xx: a retake instruction is not a failed request.

    The client renders the issue codes through the same translated hints the
    report page uses, which is only possible if the response is a normal 200.
    """
    test_client, _ = client
    headers = _headers(test_client, "rejected@example.com")
    response = _upload(test_client, headers, _rejected_photo())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "QUALITY_REJECTED"
    assert body["accepted"] is False
    assert body["issues"], "the response must carry the reasons"
    assert body["band"] is None
    assert body["unevenness"] is None
    assert body["tonal_spread"] is None
    # `measured` is the flag a reader trusts to mean a measurement happened. It
    # must be false here, and it is a separate fact from `accepted`: a mutation
    # that flipped only this one left every other assertion green and would have
    # told a caller a rejected photo had been measured.
    assert body["measured"] is False, (
        "a rejected photo was never measured, whatever the gate said about it"
    )


def test_a_rejected_photo_never_reaches_the_estimator(client, monkeypatch) -> None:
    """No band may exist for a photo that was never measured.

    Returning one — even `EVEN` — would let a caller read a lighting result for a
    photo that reached no code at all. The estimator is replaced with something
    that raises, so a route that called it anyway would fail here rather than
    quietly returning a band.
    """
    from backend.app.api import lighting as lighting_route

    def explode(_image_bytes: bytes):
        raise AssertionError("the estimator ran on a photo the gate rejected")

    monkeypatch.setattr(lighting_route, "measure_lighting", explode)

    test_client, _ = client
    headers = _headers(test_client, "no-estimator@example.com")
    response = _upload(test_client, headers, _rejected_photo())
    assert response.status_code == 200
    assert response.json()["band"] is None


def test_a_rejected_photo_says_nothing_was_measured(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "says-so@example.com")
    message = _upload(test_client, headers, _rejected_photo()).json()["message"].lower()

    assert "not measured" in message
    assert "no lighting result" in message


# --- the claims --------------------------------------------------------------


def test_the_band_is_described_as_a_property_of_the_photograph(client) -> None:
    """Every message names the photo and disclaims the person.

    `UNEVEN` covers about two thirds of the real dataset, because a close-up of
    skin under one lamp is rarely evenly lit. A message that called that "poorly
    lit" would turn a population quantile into a criticism of the reader's
    photography.
    """
    test_client, _ = client
    headers = _headers(test_client, "photograph@example.com")
    body = _upload(test_client, headers).json()

    message = body["message"].lower()
    assert "photo" in message
    assert "not your skin" in message or "nothing about your skin" in message


def test_the_safety_notice_is_always_present(client) -> None:
    for data, email in ((_photo(), "notice-ok@example.com"), (_rejected_photo(), "notice-rejected@example.com")):
        test_client, _ = client
        headers = _headers(test_client, email)
        body = _upload(test_client, headers, data).json()
        assert body["safety_notice"] == SAFETY_NOTICE


def test_the_safety_notice_says_it_is_not_a_diagnosis() -> None:
    """Presence is not the property; the disclaimer is.

    A notice that merely said "this describes how evenly one photograph is lit"
    would pass every assertion above — it is present, and it is the same constant
    on both paths — while dropping the sentence that stops a reader treating a
    lighting band as a finding about their health. Asserted against the literal
    text rather than against `SAFETY_NOTICE` itself, because comparing the notice
    to the constant it is defined as cannot fail when the constant changes.
    """
    notice = SAFETY_NOTICE.lower()

    assert "not a medical diagnosis" in notice, (
        "the notice must say this is not a diagnosis"
    )
    assert "says nothing about your skin" in notice, (
        "and that it makes no claim about the reader's skin"
    )
    assert "qualified professional" in notice, (
        "and where a real evaluation comes from"
    )


def test_a_measured_response_carries_the_gate_result_it_passed(client) -> None:
    """`accepted` and `quality` describe the gate, not the estimator.

    The three photo endpoints before this one all return the gate's own verdict
    alongside the estimate, so a client can show why a photo was accepted. A
    route that dropped the `quality` block, or that answered `accepted` from the
    estimator's own `measured` flag, would look identical in the other tests
    here — `accepted` is `True` in both cases for a photo the gate passed.
    """
    test_client, _ = client
    headers = _headers(test_client, "gate-result@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "MEASURED"
    assert body["accepted"] is True
    assert body["issues"] == []
    assert body["quality"] is not None
    assert body["quality"]["accepted"] is True
    assert body["quality"]["issues"] == []


def test_the_response_carries_no_result_source(client) -> None:
    """The other three photo endpoints carry one; this one must not.

    `result_source` distinguishes a measurement from a development mock and from
    an unavailable model. None of those three states exists for a capability
    that computes a statistic and has no mock, so a `model` value here would be a
    claim that a model produced the number.
    """
    test_client, _ = client
    headers = _headers(test_client, "no-source@example.com")
    body = _upload(test_client, headers).json()

    assert "result_source" not in body
    assert "model_version" not in body
    assert "model_name" not in body
    assert "mock" not in body


# --- the schema --------------------------------------------------------------


def test_the_response_schema_cannot_carry_a_skin_tone_field() -> None:
    """The rule whose violation is a claim about somebody's skin rather than a bug.

    The field does not exist, and `extra="forbid"` means a caller cannot add one
    silently. Both halves are asserted: the absence, and the refusal.
    """
    assert set(LightingResponse.model_fields) == {
        "status",
        "accepted",
        "issues",
        "quality",
        "measured",
        "band",
        "unevenness",
        "tonal_spread",
        "message",
        "safety_notice",
    }

    base = {
        "status": "MEASURED",
        "accepted": True,
        "measured": True,
        "band": "EVEN",
        "message": "x",
        "safety_notice": SAFETY_NOTICE,
    }
    for field, value in (
        ("skin_tone", "TYPE_IV"),
        ("fitzpatrick", 4),
        ("skin_tone_self_reported", "TYPE_III"),
        ("complexion", "medium"),
        ("ita", 32.3),
    ):
        with pytest.raises(ValidationError):
            LightingResponse(**base, **{field: value})


def test_the_response_schema_cannot_carry_an_unknown_band() -> None:
    base = {
        "status": "MEASURED",
        "accepted": True,
        "measured": True,
        "message": "x",
        "safety_notice": SAFETY_NOTICE,
    }
    for band in ("DARK", "LIGHT", "POOR", "EXCELLENT", "even", "", "UNEVEN "):
        with pytest.raises(ValidationError):
            LightingResponse(**base, band=band)


def test_the_response_schema_rejects_an_unknown_field() -> None:
    base = {
        "status": "MEASURED",
        "accepted": True,
        "measured": True,
        "band": "EVEN",
        "message": "x",
        "safety_notice": SAFETY_NOTICE,
    }
    with pytest.raises(ValidationError):
        LightingResponse(**base, confidence_category="HIGH")


def test_the_response_schema_status_is_a_closed_set() -> None:
    """`status` is the field a client branches on, so its closure is the contract.

    `band` is pinned closed above; `status` is the other half of the same promise
    and had no equivalent test. Widening it to `str` would still accept all three
    real values, so every existing test would pass, while a caller could then be
    handed `"MEASURED"`-shaped data under a status nobody has defined — and a
    client that switches on status has no branch for it.

    `NOT_MEASURED` in particular must stay distinguishable from `MEASURED`: they
    are the difference between "here is a band" and "there is no band to read".
    """
    base = {
        "accepted": True,
        "measured": True,
        "band": "EVEN",
        "message": "x",
        "safety_notice": SAFETY_NOTICE,
    }

    # The three real values are accepted.
    for status in ("MEASURED", "NOT_MEASURED", "QUALITY_REJECTED"):
        assert LightingResponse(**base, status=status).status == status

    # Anything else is refused, including near-misses and case variants.
    for status in ("measured", "Measured", "UNMEASURED", "OK", "SUCCESS", "", "MEASURED "):
        with pytest.raises(ValidationError):
            LightingResponse(**base, status=status)


def test_an_unmeasured_response_carries_no_band(client, monkeypatch) -> None:
    """A default would read as a measurement.

    The estimator only returns `measured=False` for a frame below `MIN_PIXELS`,
    which a 256-pixel working copy always clears, so the branch is driven through
    the estimator rather than through an image that cannot be built.
    """
    from ai.inference.lighting import MESSAGE_NOT_MEASURED, LightingResult
    from backend.app.api import lighting as lighting_route

    monkeypatch.setattr(
        lighting_route,
        "measure_lighting",
        lambda _bytes: LightingResult(measured=False, message=MESSAGE_NOT_MEASURED),
    )

    test_client, _ = client
    headers = _headers(test_client, "unmeasured@example.com")
    body = _upload(test_client, headers).json()

    assert body["status"] == "NOT_MEASURED"
    assert body["measured"] is False
    assert body["band"] is None
    assert body["unevenness"] is None
    # `accepted` is the capture gate's verdict and is a separate fact from
    # `measured`. The gate accepted this photo — it is the estimator that could
    # not measure it. A route that answered `accepted` from `result.measured`
    # would report a quality rejection for a photo the gate passed, and every
    # assertion above would still hold.
    assert body["accepted"] is True, (
        "the gate accepted this photo; `accepted` must not be derived from `measured`"
    )
    assert body["issues"] == [], "a photo the gate passed has no issue codes"


# --- persistence -------------------------------------------------------------


def _counts(session_factory) -> dict[str, int]:
    with session_factory() as db:
        return {
            "scans": db.scalar(select(func.count()).select_from(SkinScan)) or 0,
            "images": db.scalar(select(func.count()).select_from(ScanImage)) or 0,
            "predictions": db.scalar(select(func.count()).select_from(SkinPrediction)) or 0,
            "audit": db.scalar(select(func.count()).select_from(AuditLog)) or 0,
        }


def test_a_lighting_check_writes_no_row_at_all(client) -> None:
    """Counted, not trusted.

    A route that "stores nothing" and one that stores something look identical
    from the response, so the assertion is on the tables. A lighting band about
    an identified person's photograph is a new category of personal data with no
    deletion path, no export path and no retention rule yet.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "no-rows@example.com")
    before = _counts(session_factory)

    assert _upload(test_client, headers).status_code == 200

    assert _counts(session_factory) == before


def test_a_rejected_lighting_check_also_writes_no_row(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "no-rows-rejected@example.com")
    before = _counts(session_factory)

    assert _upload(test_client, headers, _rejected_photo()).status_code == 200

    assert _counts(session_factory) == before


def test_there_is_no_read_endpoint_for_past_lighting_checks(client) -> None:
    """Nothing is stored, so there is nothing to read back.

    The route table is asserted rather than the absence of a response, because
    "no endpoint exists" is a property of the routing table. Adding a `GET`
    beside this `POST` would mean storing results, which is M3.10's decision.
    """
    from backend.app.main import app

    lighting_paths = {path for path in app.openapi()["paths"] if "lighting" in path}
    assert lighting_paths == {ENDPOINT}
    methods = app.openapi()["paths"][ENDPOINT]
    assert set(methods) == {"post"}
