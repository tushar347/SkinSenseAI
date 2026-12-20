"""`POST /api/v1/products/suitability` — the HTTP surface, and what it must not claim.

**1. Nothing is persisted.** A verdict is derived data, recomputable on demand.
Storing it would create a durable record of "we told this user to avoid this
product" with no retention rule and no deletion path.

**2. No photograph is read and no model is called.** The profile is
self-reported, the ingredients come from the catalog or the caller, and the
rules are deterministic. `INSUFFICIENT_EVIDENCE` is a real answer here.

**3. The response carries no numeric score.** `extra="forbid"` means a future
caller cannot add one next to the verdict — a score invites a threshold, and a
threshold on a knowledge base that ships empty is a number nobody can justify.

**4. Skipped checks are returned.** A pregnancy check that did not run because
nobody asked is materially different from one that ran and found nothing.

**5. The profile comes from the caller, never from a photograph.** The service
reads `SkinProfile`'s self-reported columns and nothing else.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from backend.app.api import ratelimit
from backend.app.api.suitability import NO_EVIDENCE_MESSAGE, SAFETY_NOTICE, SuitabilityResponse
from backend.app.db.models import (
    AuditLog,
    Brand,
    Ingredient,
    OwnedProduct,
    Product,
    ProductCategory,
    ProductIngredient,
    ScanImage,
    SkinProfile,
    SkinScan,
)

PASSWORD = "password123"
ENDPOINT = "/api/v1/products/suitability"


def _headers(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _profile(test_client, headers, **values) -> None:
    payload = {
        "skin_type_self_reported": values.get("skin_type"),
        "primary_concerns": values.get("concerns", []),
        "sensitivity_self_reported": values.get("sensitivity"),
        "routine_preference": None,
        "budget_range": None,
        "notes": None,
    }
    response = test_client.put("/api/v1/skin/profile", headers=headers, json=payload)
    assert response.status_code == 200, response.text


def _ingredient(db, name: str, **values) -> Ingredient:
    row = Ingredient(name=name, **values)
    db.add(row)
    db.commit()
    return row


def _product(db, name: str, ingredients: list[Ingredient]) -> Product:
    brand = db.scalar(select(Brand).where(Brand.name == "Test Brand"))
    if brand is None:
        brand = Brand(name="Test Brand")
        db.add(brand)
        db.flush()
    category = db.scalar(select(ProductCategory).where(ProductCategory.name == "Cleanser"))
    if category is None:
        category = ProductCategory(name="Cleanser")
        db.add(category)
        db.flush()
    product = Product(name=name, brand_id=brand.id, category_id=category.id)
    db.add(product)
    db.flush()
    for ingredient in ingredients:
        db.add(ProductIngredient(product_id=product.id, ingredient_id=ingredient.id))
    db.commit()
    return product


# --- access ------------------------------------------------------------------


def test_an_anonymous_caller_is_refused(client) -> None:
    test_client, _ = client
    response = test_client.post(ENDPOINT, json={"ingredients": ["Glycerin"]})
    assert response.status_code == 401


def test_a_customer_may_ask_about_their_own_profile(client) -> None:
    """Not role-gated: it reads the caller's own `SkinProfile` and the public
    catalog, so there is no privileged capability for a role to protect."""
    test_client, _ = client
    headers = _headers(test_client, "suit@example.com")
    response = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]})
    assert response.status_code == 200, response.text


def test_the_endpoint_is_not_consent_gated(client) -> None:
    """It reads no image and creates no new processing of personal data, so
    gating it on `SCAN_PROCESSING` would be a gate on the wrong thing."""
    test_client, _ = client
    headers = _headers(test_client, "noconsent@example.com")
    consents = test_client.get("/api/v1/consents", headers=headers).json()
    assert all(item["granted"] is False for item in consents)

    response = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]})
    assert response.status_code == 200


# --- the request shape -------------------------------------------------------


def test_both_a_product_id_and_a_list_is_refused(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "both@example.com")
    response = test_client.post(
        ENDPOINT, headers=headers, json={"product_id": "x", "ingredients": ["Glycerin"]}
    )
    assert response.status_code == 422


def test_neither_a_product_id_nor_a_list_is_refused(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "neither@example.com")
    response = test_client.post(ENDPOINT, headers=headers, json={})
    assert response.status_code == 422


def test_an_unknown_field_is_refused(client) -> None:
    """`extra="forbid"` on the request, so a caller cannot smuggle a `skin_type`
    the server would have to trust."""
    test_client, _ = client
    headers = _headers(test_client, "extra@example.com")
    response = test_client.post(
        ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"], "skin_type": "OILY"}
    )
    assert response.status_code == 422


def test_an_empty_ingredient_list_is_refused(client) -> None:
    """An empty list is indistinguishable from "no ingredients", and answering it
    would mean answering a question nobody asked."""
    test_client, _ = client
    headers = _headers(test_client, "empty@example.com")
    response = test_client.post(ENDPOINT, headers=headers, json={"ingredients": []})
    assert response.status_code == 422


def test_blank_entries_are_dropped_before_assessment(client) -> None:
    """A blank name would come back as an unknown ingredient and inflate the
    "could not review" count for a reason that is the caller's typo."""
    test_client, _ = client
    headers = _headers(test_client, "blank@example.com")
    body = test_client.post(
        ENDPOINT, headers=headers, json={"ingredients": ["Glycerin", "  ", ""]}
    ).json()
    assert body["unknown_ingredients"] == ["Glycerin"]


def test_an_unknown_product_is_a_404(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "missing@example.com")
    response = test_client.post(
        ENDPOINT, headers=headers, json={"product_id": "00000000-0000-0000-0000-000000000000"}
    )
    assert response.status_code == 404


# --- the verdict -------------------------------------------------------------


def test_an_unknown_ingredient_returns_insufficient_evidence(client) -> None:
    """The knowledge base ships empty, so this is what every product returns
    today. It must not read as "fine"."""
    test_client, _ = client
    headers = _headers(test_client, "unknown@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Unobtainium"]}).json()

    assert body["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert body["message"] == NO_EVIDENCE_MESSAGE
    assert "Unobtainium" in body["unknown_ingredients"]


def test_a_reviewed_harmless_ingredient_returns_good(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _ingredient(
            db,
            "Glycerin",
            source="A reviewed reference",
            confidence="MEDIUM",
            irritancy="NONE_KNOWN",
            comedogenicity="NONE_KNOWN",
            pregnancy_flag="NO_KNOWN_CONCERN",
            sensitivity_flag="NO_KNOWN_CONCERN",
        )
    headers = _headers(test_client, "good@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}).json()
    assert body["verdict"] == "GOOD"


def test_a_reviewed_avoid_flag_returns_avoid_with_its_source(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _ingredient(
            db,
            "Fragrance",
            source="A reviewed reference",
            confidence="HIGH",
            sensitivity_flag="AVOID",
        )
    headers = _headers(test_client, "avoid@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Fragrance"]}).json()

    assert body["verdict"] == "AVOID"
    assert body["reasons"][0]["source"] == "A reviewed reference"
    assert body["reasons"][0]["confidence"] == "HIGH"
    assert body["reasons"][0]["ingredient"] == "Fragrance"


def test_a_catalog_product_is_assessed_from_its_ingredients(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        glycerin = _ingredient(
            db,
            "Glycerin",
            source="A reviewed reference",
            confidence="MEDIUM",
            irritancy="NONE_KNOWN",
            comedogenicity="NONE_KNOWN",
            pregnancy_flag="NO_KNOWN_CONCERN",
            sensitivity_flag="NO_KNOWN_CONCERN",
        )
        product = _product(db, "Test Cleanser", [glycerin])
        product_id = product.id

    headers = _headers(test_client, "product@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"product_id": product_id}).json()
    assert body["verdict"] == "GOOD"


def test_a_catalog_product_with_an_unreviewed_ingredient_is_insufficient(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        unknown = _ingredient(db, "Unobtainium")
        product = _product(db, "Test Cleanser", [unknown])
        product_id = product.id

    headers = _headers(test_client, "productunknown@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"product_id": product_id}).json()
    assert body["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert body["unreviewed_ingredients"] == ["Unobtainium"]


# --- the profile is read from the caller -------------------------------------


def test_the_profile_is_read_from_the_callers_own_row(client) -> None:
    """A `HIGH` self-reported sensitivity must escalate a caution to avoid. If
    the endpoint ignored the profile, the verdict would be the same for everyone
    and the escalation would be unreachable over HTTP."""
    test_client, session_factory = client
    with session_factory() as db:
        _ingredient(
            db,
            "Fragrance",
            source="A reviewed reference",
            confidence="MEDIUM",
            sensitivity_flag="CAUTION",
        )

    calm = _headers(test_client, "calm@example.com")
    _profile(test_client, calm, sensitivity="NONE")
    calm_verdict = test_client.post(
        ENDPOINT, headers=calm, json={"ingredients": ["Fragrance"]}
    ).json()["verdict"]

    sensitive = _headers(test_client, "sensitive@example.com")
    _profile(test_client, sensitive, sensitivity="HIGH")
    sensitive_verdict = test_client.post(
        ENDPOINT, headers=sensitive, json={"ingredients": ["Fragrance"]}
    ).json()["verdict"]

    assert calm_verdict == "OKAY"
    assert sensitive_verdict == "AVOID"


def test_another_accounts_profile_is_never_read(client) -> None:
    """Two accounts, one with a sensitive profile and one without. The one
    without must not inherit the other's escalation."""
    test_client, session_factory = client
    with session_factory() as db:
        _ingredient(
            db,
            "Fragrance",
            source="A reviewed reference",
            confidence="MEDIUM",
            sensitivity_flag="CAUTION",
        )

    sensitive = _headers(test_client, "owner@example.com")
    _profile(test_client, sensitive, sensitivity="HIGH")

    other = _headers(test_client, "other@example.com")
    body = test_client.post(ENDPOINT, headers=other, json={"ingredients": ["Fragrance"]}).json()
    assert body["verdict"] == "OKAY"


def test_a_user_with_no_profile_gets_every_check_reported_as_skipped(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "noprofile@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}).json()
    assert len(body["skipped_checks"]) == 3


def test_a_concern_from_the_profile_makes_comedogenicity_relevant(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _ingredient(
            db,
            "Coconut Oil",
            source="A reviewed reference",
            confidence="MEDIUM",
            comedogenicity="HIGH",
        )

    without = _headers(test_client, "without@example.com")
    _profile(test_client, without, concerns=[])
    without_verdict = test_client.post(
        ENDPOINT, headers=without, json={"ingredients": ["Coconut Oil"]}
    ).json()["verdict"]

    with_concern = _headers(test_client, "withconcern@example.com")
    _profile(test_client, with_concern, concerns=["acne"])
    with_verdict = test_client.post(
        ENDPOINT, headers=with_concern, json={"ingredients": ["Coconut Oil"]}
    ).json()["verdict"]

    assert without_verdict == "GOOD"
    assert with_verdict == "OKAY"


# --- what the response must not carry ----------------------------------------


def test_the_response_carries_no_numeric_score(client) -> None:
    """A score invites a threshold, and a threshold on a knowledge base that
    ships empty is a number nobody can justify."""
    test_client, _ = client
    headers = _headers(test_client, "noscore@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}).json()
    forbidden = {"score", "rating", "rank", "confidence_score", "points", "percent"}
    assert forbidden.isdisjoint(body.keys())


def test_the_response_schema_rejects_a_score_field() -> None:
    payload = {
        "verdict": "GOOD",
        "message": "x",
        "safety_notice": SAFETY_NOTICE,
        "score": 0.9,
    }
    with pytest.raises(ValidationError):
        SuitabilityResponse(**payload)


def test_the_safety_notice_is_always_present(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "notice@example.com")
    body = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}).json()
    assert body["safety_notice"] == SAFETY_NOTICE
    assert "not medical advice" in body["safety_notice"].lower()


def test_nothing_is_persisted(client) -> None:
    """Counted rather than trusted."""
    test_client, session_factory = client
    headers = _headers(test_client, "persist@example.com")
    assert test_client.post(
        ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}
    ).status_code == 200

    with session_factory() as db:
        for model in (SkinScan, ScanImage, OwnedProduct, AuditLog):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__


def test_the_endpoint_does_not_change_the_callers_profile(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "unchanged@example.com")
    _profile(test_client, headers, sensitivity="HIGH", concerns=["acne"])
    before = test_client.get("/api/v1/skin/profile", headers=headers).json()

    test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]})

    after = test_client.get("/api/v1/skin/profile", headers=headers).json()
    assert after["sensitivity_self_reported"] == before["sensitivity_self_reported"]
    assert after["primary_concerns"] == before["primary_concerns"]


# --- the rate limit ----------------------------------------------------------


def test_the_suitability_bucket_is_actually_called(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "ratelimit@example.com")

    limit, _window = ratelimit.LIMITS["product_suitability"]
    for _ in range(limit):
        assert test_client.post(
            ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]}
        ).status_code == 200

    refused = test_client.post(ENDPOINT, headers=headers, json={"ingredients": ["Glycerin"]})
    assert refused.status_code == 429


def test_the_rate_limit_is_keyed_by_account(client) -> None:
    test_client, _ = client
    first = _headers(test_client, "one@example.com")
    second = _headers(test_client, "two@example.com")

    limit, _window = ratelimit.LIMITS["product_suitability"]
    for _ in range(limit):
        test_client.post(ENDPOINT, headers=first, json={"ingredients": ["Glycerin"]})
    assert test_client.post(
        ENDPOINT, headers=first, json={"ingredients": ["Glycerin"]}
    ).status_code == 429
    assert test_client.post(
        ENDPOINT, headers=second, json={"ingredients": ["Glycerin"]}
    ).status_code == 200
