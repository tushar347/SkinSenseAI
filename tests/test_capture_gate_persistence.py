"""What the capture gate measured must reach the database and the response.

`tests/test_quality.py` pins the gate itself: which images it accepts, which it
rejects, and why each threshold is where it is. This file pins the other half,
which nothing was checking — **that the measurements survive the trip through the
route, into the row, and back out to a client.**

The gap was found by mutation, not by reading. Removing `sharpness=quality.sharpness`
from the route left the whole suite green, and so did dropping `sharpness` from
`ImageQualityResponse`, hardcoding `accepted=True`, and emptying `issues`. Every
one of those is a way for the gate to be measured correctly and then discarded,
which is worse than not measuring at all: the report page would show a scan that
claims to have been assessed and carries none of the evidence.

The strongest available assertion is that the stored row equals what
`assess_image_quality` returns for the same bytes. That pins "the route stores
what the gate measured" without restating a single threshold, so it cannot go
stale when a threshold is retuned.
"""

from __future__ import annotations

import random
from io import BytesIO

from PIL import Image

from ai.inference.quality import assess_image_quality
from backend.app.db.models import ImageQualityResult

MEASURED_FIELDS = ("sharpness", "clipped_fraction", "flatness", "skin_fraction")


def _png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _photo(size=(400, 400), seed: int = 2026) -> bytes:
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


def _headers(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": "password123"}
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    test_client.put(
        "/api/v1/consents/SCAN_PROCESSING", headers=headers, json={"granted": True}
    )
    return headers


def _upload(test_client, headers, image_bytes: bytes) -> dict:
    response = test_client.post(
        "/api/v1/skin/scan",
        headers=headers,
        files={"image": ("skin.png", image_bytes, "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _stored(session_factory, scan_id: str) -> ImageQualityResult:
    with session_factory() as session:
        row = session.query(ImageQualityResult).filter_by(scan_id=scan_id).one()
        # Touch every attribute before the session closes, so the assertions
        # below compare values rather than expired proxies.
        session.expunge(row)
        return row


# --- an accepted photo --------------------------------------------------------


def test_an_accepted_photo_stores_what_the_gate_measured(client) -> None:
    """The stored row equals the gate's own output for the same bytes.

    Restating the thresholds here would make this test a second, weaker copy of
    `test_quality.py` that silently disagrees the moment one is retuned.
    Comparing against `assess_image_quality` pins the property that matters —
    the route does not discard, round again, or substitute any measurement.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "accepted@example.com")
    image_bytes = _photo()
    measured = assess_image_quality(image_bytes)

    body = _upload(test_client, headers, image_bytes)
    row = _stored(session_factory, body["scan_id"])

    assert measured.accepted is True, measured.issues
    assert body["status"] != "QUALITY_REJECTED"

    for field in MEASURED_FIELDS:
        expected = getattr(measured, field)
        assert expected is not None, f"the gate did not measure {field}"
        assert getattr(row, field) == expected, f"{field} was not stored as measured"
        assert body["quality"][field] == expected, f"{field} was not returned as measured"

    assert row.accepted is True
    assert row.issues == []
    assert (row.width, row.height) == (400, 400)


def test_the_response_carries_every_measurement_the_gate_took(client) -> None:
    """A field the response drops is a field the report page can never show.

    `ImageQualityResponse` gives the four M3.1 fields `= None` defaults so a row
    written before the change serialises as `None` rather than a stale number.
    That default is exactly what makes a dropped field invisible: the response
    would still validate, the scan would still succeed, and the field would read
    as "not measured" instead of "not sent".
    """
    test_client, _ = client
    headers = _headers(test_client, "fields@example.com")
    body = _upload(test_client, headers, _photo())

    for field in MEASURED_FIELDS:
        assert field in body["quality"], f"{field} is absent from the response"
        assert body["quality"][field] is not None, f"{field} was measured but sent as null"


def test_an_accepted_scan_does_not_carry_the_rejected_scan_message(client) -> None:
    """The two branches of the message must not be interchangeable.

    Mutating `if not quality.accepted else prediction.message` to
    `or prediction.message` leaves every rejected scan correct and gives every
    accepted scan a headline saying nothing was analysed.
    """
    test_client, _ = client
    headers = _headers(test_client, "accepted-message@example.com")
    body = _upload(test_client, headers, _photo())

    assert body["status"] != "QUALITY_REJECTED"
    assert "not analysed" not in body["message"].lower(), body["message"]


# --- a rejected photo ---------------------------------------------------------


def test_a_rejected_photo_stores_the_rejection_and_its_reasons(client) -> None:
    """`accepted` and `issues` are the two fields a reader acts on.

    A row that claims acceptance for an image the gate refused would put a
    rejected photo into the accepted column of every report and every export.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "rejected@example.com")
    image_bytes = _photo((32, 32))
    measured = assess_image_quality(image_bytes)

    body = _upload(test_client, headers, image_bytes)
    row = _stored(session_factory, body["scan_id"])

    assert measured.accepted is False
    assert body["status"] == "QUALITY_REJECTED"
    assert "IMAGE_TOO_SMALL" in measured.issues

    assert row.accepted is False, "a rejected photo was stored as accepted"
    assert row.issues == measured.issues, "the reasons for the rejection were not stored"
    assert body["quality"]["accepted"] is False
    assert body["quality"]["issues"] == measured.issues


def test_a_rejected_photo_still_records_every_measurement(client) -> None:
    """The measurements are why the rejection happened, so they must be kept.

    It would be easy to store them only for accepted scans, on the reasoning that
    a rejected one has no result. But the reasons are the result: without them a
    reader cannot tell a rejected photo from a photo that was never assessed.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "rejected-measurements@example.com")
    image_bytes = _photo((32, 32))
    measured = assess_image_quality(image_bytes)

    body = _upload(test_client, headers, image_bytes)
    row = _stored(session_factory, body["scan_id"])

    for field in MEASURED_FIELDS:
        expected = getattr(measured, field)
        assert getattr(row, field) == expected, f"{field} was not stored for a rejected scan"
        assert body["quality"][field] == expected


def test_the_scan_and_its_quality_row_are_one_to_one(client) -> None:
    """`scan_id` is unique on the quality table, so a second row cannot appear.

    `scan_response` reads `scan.quality` as a single object. Two rows for one
    scan would make which one is returned depend on the database's ordering.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "one-to-one@example.com")
    body = _upload(test_client, headers, _photo())

    with session_factory() as session:
        rows = session.query(ImageQualityResult).filter_by(scan_id=body["scan_id"]).all()
        assert len(rows) == 1
        assert rows[0].scan_id == body["scan_id"]
