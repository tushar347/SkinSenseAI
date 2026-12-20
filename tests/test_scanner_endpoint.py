"""`POST /api/v1/scanner/inspect` — the HTTP surface, and what it must not claim.

**1. Nothing is persisted.** No row, no image, no audit entry. The parsed
ingredient list is data about what the user owns and no retention rule exists
for it yet. The test counts the tables rather than trusting the route.

**2. Every token read from the label appears in the response, matched or not.**
An unmatched token is reported with `matched=false`, never dropped and never
corrected — a shortened list is a different product.

**3. A mock OCR result is labelled as a mock.** `is_mock` is true and
`ocr_status` is `OCR_MOCK`, and the mock produces no text at all, so a
development server cannot hand a user a plausible-looking ingredient list that
no reader produced.

**4. The three no-text states are told apart.** Unavailable, mock and failed
each get their own sentence, because "no text was found" for all three would
send an operator to the wrong place.

**5. The endpoint does not give a suitability verdict.** That is M3.7, which
reads the knowledge base with its sources and confidences. A route deciding a
verdict from an OCR read would compound two failure modes.

**6. The rate limit is actually called.** `scanner_inspect` was declared in
`LIMITS` and never passed to `rate_limit_check`, so the limit looked enforced in
the configuration and was not.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import func, select

from backend.app.api import ratelimit
from backend.app.db.models import AuditLog, Ingredient, IngredientAlias, OwnedProduct, ScanImage, SkinScan
from backend.app.scanner import routes as scanner_routes
from backend.app.scanner.ocr_base import OCR_FAILED, OCR_MOCK, OCR_OK, OCR_UNAVAILABLE, BaseOcrAdapter, OcrResult

PASSWORD = "password123"
ENDPOINT = "/api/v1/scanner/inspect"

LABEL_TEXT = "Ingredients: Aqua, Niacinamide, Unobtainium"


def _headers(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _label_photo() -> bytes:
    """A small PNG. Its pixels are irrelevant: the OCR reader is injected."""
    image = Image.new("RGB", (64, 64), (240, 240, 240))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _upload(test_client, headers, data: bytes | None = None, filename: str = "label.png"):
    return test_client.post(
        ENDPOINT,
        headers=headers,
        files={"image": (filename, data if data is not None else _label_photo(), "image/png")},
    )


class _Reader(BaseOcrAdapter):
    """An injected reader, so the route is tested against known text."""

    name = "injected"

    def __init__(self, text: str = LABEL_TEXT, status: str = OCR_OK, error: str | None = None):
        self.text = text
        self.status = status
        self.error = error

    def available(self) -> bool:
        return True

    def read(self, image_bytes: bytes) -> OcrResult:
        return OcrResult(
            text=self.text, provider=self.name, status=self.status, error=self.error
        )


class _Absent(BaseOcrAdapter):
    name = "absent"

    def available(self) -> bool:
        return False

    def read(self, image_bytes: bytes) -> OcrResult:  # pragma: no cover
        raise AssertionError("an unavailable reader must not be asked to read")


@pytest.fixture()
def reader(monkeypatch):
    """Replace the resolver the route imports.

    The route binds the service function as `resolve_ocr_read` so that this
    fixture can substitute it without a name that also appears in the service
    module — patching a shared name would leak between modules under test.

    The substitution mirrors the resolver's own contract rather than calling
    `adapter.read` directly: an unavailable reader must resolve to
    `OCR_UNAVAILABLE` without being asked to read, which is exactly the rule the
    route depends on and the reason this fixture cannot simply forward.
    """
    from backend.app.scanner.ocr_service import NO_READER_MESSAGE

    def install(adapter: BaseOcrAdapter) -> None:
        def fake_read(image_bytes, settings, readers=None) -> OcrResult:
            if not adapter.available():
                return OcrResult(
                    text="",
                    provider="none",
                    status=OCR_UNAVAILABLE,
                    error=NO_READER_MESSAGE,
                )
            return adapter.read(image_bytes)

        monkeypatch.setattr(scanner_routes, "resolve_ocr_read", fake_read)

    return install


# --- access ------------------------------------------------------------------


def test_an_anonymous_caller_is_refused(client) -> None:
    test_client, _ = client
    response = test_client.post(
        ENDPOINT, files={"image": ("label.png", _label_photo(), "image/png")}
    )
    assert response.status_code == 401


def test_a_customer_may_inspect_a_label_they_uploaded(client, reader) -> None:
    """Not role-gated: it reads only the caller's own bytes and touches no other
    account, so there is no privileged capability for a role to protect."""
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "scanner@example.com")
    response = _upload(test_client, headers)
    assert response.status_code == 200, response.text
    assert response.json()["ocr_status"] == OCR_OK


def test_a_non_image_upload_is_refused(client, reader) -> None:
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "notimage@example.com")
    response = _upload(test_client, headers, data=b"this is definitely not a png")
    assert response.status_code == 400


def test_an_oversized_upload_is_refused(client, reader) -> None:
    from backend.app.core.config import get_settings

    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "big@example.com")
    limit = get_settings().max_upload_bytes
    response = _upload(test_client, headers, data=b"\x89PNG\r\n\x1a\n" + b"0" * (limit + 1))
    assert response.status_code == 413


# --- the read ----------------------------------------------------------------


def test_the_text_and_the_reader_are_reported(client, reader) -> None:
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "read@example.com")
    body = _upload(test_client, headers).json()
    assert body["text"] == LABEL_TEXT
    assert body["ocr_provider"] == "injected"
    assert body["is_mock"] is False


def test_matched_ingredients_resolve_through_the_knowledge_base(client, reader) -> None:
    """`Niacinamide` is matched by its own name and `Niacinamide (3%)` by an
    alias, and the response carries the canonical name for both.

    The bracket case is the one that was broken: an earlier parser stripped
    parentheses as edge noise, so `Niacinamide (3%)` became `Niacinamide (3%`,
    matched no alias, and was reported as an unmatched ingredient — an
    incomplete list caused by the parser rather than by the label.
    """
    test_client, session_factory = client
    with session_factory() as db:
        niacinamide = Ingredient(name="Niacinamide", source="handbook", confidence="MEDIUM")
        db.add(niacinamide)
        db.flush()
        db.add(IngredientAlias(ingredient_id=niacinamide.id, alias="Niacinamide (3%)"))
        db.commit()

    reader(_Reader("Ingredients: Aqua, Niacinamide, Niacinamide (3%)"))
    headers = _headers(test_client, "match@example.com")
    body = _upload(test_client, headers).json()

    assert body["ingredient_names"] == ["Water", "Niacinamide"]
    matched = {item["matched_name"] for item in body["ingredients"] if item["matched"]}
    assert matched == {"Water", "Niacinamide"}
    assert body["unmatched_count"] == 0
    assert body["complete"] is True


def test_an_unmatched_token_is_reported_rather_than_dropped(client, reader) -> None:
    """A shortened list is a different product.

    `Niacinamide` is unmatched here too: the knowledge base has no row for it,
    and inventing one would be the parser guessing. So the response reports two
    unmatched tokens out of three, which is the honest count.
    """
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "unmatched@example.com")
    body = _upload(test_client, headers).json()

    assert body["unmatched_count"] == 2
    assert body["complete"] is False
    names = [item["name"] for item in body["ingredients"]]
    assert names == ["Aqua", "Niacinamide", "Unobtainium"]
    unmatched = [item for item in body["ingredients"] if not item["matched"]]
    assert len(unmatched) == 2
    assert all(item["matched_name"] is None for item in unmatched)


def test_facts_are_returned_for_every_matched_ingredient(client, reader) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        db.add(
            Ingredient(
                name="Niacinamide",
                source="handbook",
                confidence="MEDIUM",
                function="conditioning",
            )
        )
        db.commit()

    reader(_Reader())
    headers = _headers(test_client, "facts@example.com")
    body = _upload(test_client, headers).json()

    facts = {item["name"]: item for item in body["facts"]}
    assert "Niacinamide" in facts
    assert facts["Niacinamide"]["reviewed"] is True
    assert facts["Niacinamide"]["source"] == "handbook"
    assert facts["Niacinamide"]["function"] == "conditioning"


def test_an_ingredient_the_knowledge_base_does_not_hold_is_still_reported(client, reader) -> None:
    """`Water` resolves through the INCI table and has no database row, so the
    response must say it is unknown rather than omit it or imply it is fine."""
    test_client, _ = client
    reader(_Reader("Ingredients: Aqua"))
    headers = _headers(test_client, "unknown@example.com")
    body = _upload(test_client, headers).json()

    facts = body["facts"]
    assert len(facts) == 1
    assert facts[0]["name"] == "Water"
    assert facts[0]["known"] is False
    assert facts[0]["reviewed"] is False
    assert facts[0]["irritancy"] == "UNKNOWN"


def test_may_contain_is_kept_out_of_the_ingredient_list(client, reader) -> None:
    test_client, _ = client
    reader(_Reader("Ingredients: Aqua, Niacinamide\nMay contain: Nuts"))
    headers = _headers(test_client, "maycontain@example.com")
    body = _upload(test_client, headers).json()

    assert body["may_contain"] == ["Nuts"]
    assert "Nuts" not in body["ingredient_names"]


def test_a_barcode_is_reported_when_one_is_decoded(client, reader) -> None:
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "barcode@example.com")
    body = _upload(test_client, headers).json()
    assert "barcode" in body


# --- the three no-text states ------------------------------------------------


def test_no_reader_installed_is_reported_as_unavailable(client, reader) -> None:
    test_client, _ = client
    reader(_Absent())
    headers = _headers(test_client, "unavailable@example.com")
    body = _upload(test_client, headers).json()

    assert body["ocr_status"] == OCR_UNAVAILABLE
    assert body["is_mock"] is False
    assert body["ingredients"] == []
    assert "install" in body["status_message"].lower()


def test_a_failing_reader_is_reported_as_a_failure_with_its_reason(client, reader) -> None:
    """An empty result with no reason reads as 'this label has no text'."""
    test_client, _ = client
    reader(_Reader(text="", status=OCR_FAILED, error="OSError: model file missing"))
    headers = _headers(test_client, "failed@example.com")
    body = _upload(test_client, headers).json()

    assert body["ocr_status"] == OCR_FAILED
    assert body["is_mock"] is False
    assert body["ocr_error"] is not None and "OSError" in body["ocr_error"]
    assert any("failure" in note.lower() for note in body["notes"])


def test_a_mock_read_is_labelled_and_produces_no_ingredients(client, reader) -> None:
    """The mock returns no text, so a development server cannot hand a user an
    ingredient list no reader produced."""
    test_client, _ = client
    reader(_Reader(text="", status=OCR_MOCK))
    headers = _headers(test_client, "mock@example.com")
    body = _upload(test_client, headers).json()

    assert body["ocr_status"] == OCR_MOCK
    assert body["is_mock"] is True
    assert body["ingredients"] == []
    assert body["ingredient_names"] == []
    assert "mock" in body["status_message"].lower()


def test_the_three_no_text_states_have_three_different_sentences(client, reader) -> None:
    """One shared 'no text was found' would send an operator to the wrong place."""
    test_client, _ = client
    headers = _headers(test_client, "states@example.com")
    messages = set()
    for adapter in (
        _Absent(),
        _Reader(text="", status=OCR_MOCK),
        _Reader(text="", status=OCR_FAILED, error="OSError: boom"),
    ):
        reader(adapter)
        messages.add(_upload(test_client, headers).json()["status_message"])
    assert len(messages) == 3


# --- what the endpoint must not do -------------------------------------------


def test_nothing_is_persisted(client, reader) -> None:
    """Counted rather than trusted: a route that stores nothing and one that
    stores something look identical from the response."""
    test_client, session_factory = client
    reader(_Reader())
    headers = _headers(test_client, "persist@example.com")
    assert _upload(test_client, headers).status_code == 200

    with session_factory() as db:
        for model in (SkinScan, ScanImage, OwnedProduct, AuditLog):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__


def test_the_response_carries_no_suitability_verdict(client, reader) -> None:
    """A verdict here would be decided from an OCR read, compounding a misread
    name with a claim about the wrong substance."""
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "noverdict@example.com")
    body = _upload(test_client, headers).json()
    forbidden = {"verdict", "suitability", "rating", "good", "okay", "avoid", "score"}
    assert forbidden.isdisjoint(body.keys())
    for item in body["facts"]:
        assert forbidden.isdisjoint(item.keys())


def test_the_response_schema_rejects_an_unknown_field() -> None:
    """`extra="forbid"` so a field added by a future caller cannot travel
    silently — in particular, a verdict."""
    from pydantic import ValidationError

    from backend.app.scanner.routes import InspectResponse

    payload = {
        "ocr_provider": "x",
        "ocr_status": OCR_OK,
        "is_mock": False,
        "text": "",
        "status_message": "x",
        "message": "x",
        "verdict": "AVOID",
    }
    with pytest.raises(ValidationError):
        InspectResponse(**payload)


def test_the_confirmation_message_asks_the_user_to_check_the_read(client, reader) -> None:
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "confirm@example.com")
    body = _upload(test_client, headers).json()
    assert "Confirm" in body["message"]


# --- the rate limit ----------------------------------------------------------


def test_the_scanner_bucket_is_actually_called(client, reader) -> None:
    """`scanner_inspect` was declared in `LIMITS` and never passed to
    `rate_limit_check`, so the limit looked enforced and was not."""
    test_client, _ = client
    reader(_Reader())
    headers = _headers(test_client, "ratelimit@example.com")

    limit, window = ratelimit.LIMITS["scanner_inspect"]
    for _ in range(limit):
        assert _upload(test_client, headers).status_code == 200

    refused = _upload(test_client, headers)
    assert refused.status_code == 429
    assert refused.headers.get("Retry-After") is not None


def test_the_rate_limit_is_keyed_by_account_not_by_address(client, reader) -> None:
    """Keying by IP is unsafe behind Bangladeshi carrier NAT, and this endpoint
    is authenticated, so the key is the account."""
    test_client, _ = client
    reader(_Reader())
    first = _headers(test_client, "one@example.com")
    second = _headers(test_client, "two@example.com")

    limit, _window = ratelimit.LIMITS["scanner_inspect"]
    for _ in range(limit):
        assert _upload(test_client, first).status_code == 200
    assert _upload(test_client, first).status_code == 429

    assert _upload(test_client, second).status_code == 200, "another account must not be throttled"
