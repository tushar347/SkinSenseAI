"""`GET /api/v1/products/recommendations` — the HTTP surface, and what it must not claim.

**1. Nothing is persisted.** A recommendation list is derived from the catalog
and the caller's own profile. Storing it would create a durable record of what
we told a named person to put on their skin.

**2. No photograph is read and no model is called.** Every verdict comes from the
M3.7 rules over catalog ingredients, and the profile is self-reported. There is
no AI output in this response, so there is nothing to demo-flag — a `mock` or
`result_source` field would be a claim about a computation that does not exist.

**3. The response carries no score, rating or rank.** `extra="forbid"` on every
model means a future caller cannot add one next to the list.

**4. Missing signals are returned.** A reader who is told the list is ordered by
structure, but is not told that rating and availability do not exist, will assume
they were used.

**5. The verdicts come from the one implementation.** A product's verdict over
HTTP is the verdict M3.7 would give for the same ingredients and profile.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from backend.app.api import ratelimit
from backend.app.api.recommendation import NOT_MEDICAL_ADVICE, RecommendationResponse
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
ENDPOINT = "/api/v1/recommendations"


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
        "budget_range": values.get("budget"),
        "notes": None,
    }
    response = test_client.put("/api/v1/skin/profile", headers=headers, json=payload)
    assert response.status_code == 200, response.text


def _ingredient(db, name: str, **values) -> Ingredient:
    row = Ingredient(name=name, **values)
    db.add(row)
    db.commit()
    return row


def _reviewed(db, name: str, **values) -> Ingredient:
    defaults = {
        "source": "A reviewed reference",
        "confidence": "MEDIUM",
        "irritancy": "NONE_KNOWN",
        "comedogenicity": "NONE_KNOWN",
        "pregnancy_flag": "NO_KNOWN_CONCERN",
        "sensitivity_flag": "NO_KNOWN_CONCERN",
    }
    defaults.update(values)
    return _ingredient(db, name, **defaults)


def _product(
    db,
    name: str,
    ingredients: list[Ingredient],
    *,
    price: float | None = 500.0,
    role: str | None = "CLEANSER",
    brand: str = "Test Brand",
    category: str = "Cleanser",
) -> Product:
    brand_row = db.scalar(select(Brand).where(Brand.name == brand))
    if brand_row is None:
        brand_row = Brand(name=brand)
        db.add(brand_row)
        db.flush()
    category_row = db.scalar(select(ProductCategory).where(ProductCategory.name == category))
    if category_row is None:
        category_row = ProductCategory(name=category)
        db.add(category_row)
        db.flush()
    product = Product(
        name=name,
        brand_id=brand_row.id,
        category_id=category_row.id,
        routine_role=role,
        price=price,
    )
    db.add(product)
    db.flush()
    for ingredient in ingredients:
        db.add(ProductIngredient(product_id=product.id, ingredient_id=ingredient.id))
    db.commit()
    return product


# --- access ------------------------------------------------------------------


def test_an_anonymous_caller_is_refused(client) -> None:
    test_client, _ = client
    assert test_client.get(ENDPOINT).status_code == 401


def test_a_customer_may_ask_for_their_own_recommendations(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "rec@example.com")
    response = test_client.get(ENDPOINT, headers=headers)
    assert response.status_code == 200, response.text


def test_the_endpoint_is_not_consent_gated(client) -> None:
    """It reads no image and creates no new processing of personal data, so
    gating it on `SCAN_PROCESSING` would be a gate on the wrong thing."""
    test_client, _ = client
    headers = _headers(test_client, "recnoconsent@example.com")
    consents = test_client.get("/api/v1/consents", headers=headers).json()
    assert all(item["granted"] is False for item in consents)
    assert test_client.get(ENDPOINT, headers=headers).status_code == 200


def test_a_limit_above_the_maximum_is_refused(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recbiglimit@example.com")
    assert test_client.get(ENDPOINT, headers=headers, params={"limit": 5000}).status_code == 422


def test_a_limit_below_one_is_refused(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "reczerolimit@example.com")
    assert test_client.get(ENDPOINT, headers=headers, params={"limit": 0}).status_code == 422


# --- the central rule over HTTP ----------------------------------------------


def test_an_unreviewed_product_is_unassessed_not_recommended(client) -> None:
    """The knowledge base ships empty, so this is what the catalog returns."""
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Unreviewed Cleanser", [_ingredient(db, "Unobtainium")])

    headers = _headers(test_client, "recunreviewed@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["recommendations"] == []
    assert len(body["unassessed_products"]) == 1
    assert body["unassessed_products"][0]["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert body["unassessed_products"][0]["reason_code"] == "UNREVIEWED_INGREDIENTS"


def test_a_reviewed_product_is_recommended(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Reviewed Cleanser", [_reviewed(db, "Glycerin")])

    headers = _headers(test_client, "recreviewed@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()

    assert len(body["recommendations"]) == 1
    assert body["recommendations"][0]["verdict"] == "GOOD"
    assert body["unassessed_products"] == []


def test_a_reviewed_avoid_ingredient_puts_the_product_in_not_recommended(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Fragranced", [_reviewed(db, "Fragrance", sensitivity_flag="AVOID")])

    headers = _headers(test_client, "recavoid@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["recommendations"] == []
    assert body["not_recommended"][0]["reason_code"] == "AVOID_VERDICT"
    assert body["not_recommended"][0]["reasons"][0]["source"] == "A reviewed reference"


def test_a_product_with_no_ingredients_is_unassessed(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Empty Cleanser", [])

    headers = _headers(test_client, "recempty@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["recommendations"] == []
    assert body["unassessed_products"][0]["reason_code"] == "NO_INGREDIENTS_RECORDED"


def test_an_empty_catalog_returns_three_empty_buckets(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "reccatalog@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    assert body["recommendations"] == []
    assert body["not_recommended"] == []
    assert body["unassessed_products"] == []


# --- the verdict comes from the one implementation ---------------------------


def test_the_verdict_over_http_is_the_verdict_suitability_would_give(client) -> None:
    """The two endpoints must not be able to disagree about a product a user is
    holding."""
    test_client, session_factory = client
    with session_factory() as db:
        product = _product(db, "Shared", [_reviewed(db, "Fragrance", sensitivity_flag="CAUTION")])
        product_id = product.id

    headers = _headers(test_client, "recsame@example.com")
    _profile(test_client, headers, sensitivity="HIGH")

    recommended = test_client.get(ENDPOINT, headers=headers).json()
    suitability = test_client.post(
        "/api/v1/products/suitability", headers=headers, json={"product_id": product_id}
    ).json()

    entry = recommended["not_recommended"][0]
    assert entry["verdict"] == suitability["verdict"] == "AVOID"
    assert entry["reasons"][0]["rule"] == suitability["reasons"][0]["rule"]


def test_the_profile_is_read_from_the_callers_own_row(client) -> None:
    """A `HIGH` self-reported sensitivity escalates a caution to avoid. If the
    endpoint ignored the profile, the two accounts would get the same list."""
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Fragranced", [_reviewed(db, "Fragrance", sensitivity_flag="CAUTION")])

    calm = _headers(test_client, "reccalm@example.com")
    _profile(test_client, calm, sensitivity="NONE", budget="ANY")
    calm_body = test_client.get(ENDPOINT, headers=calm).json()

    sensitive = _headers(test_client, "recsensitive@example.com")
    _profile(test_client, sensitive, sensitivity="HIGH", budget="ANY")
    sensitive_body = test_client.get(ENDPOINT, headers=sensitive).json()

    assert calm_body["not_recommended"][0]["verdict"] == "OKAY"
    assert sensitive_body["not_recommended"][0]["verdict"] == "AVOID"


def test_another_accounts_profile_is_never_read(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Fragranced", [_reviewed(db, "Fragrance", sensitivity_flag="CAUTION")])

    owner = _headers(test_client, "recowner@example.com")
    _profile(test_client, owner, sensitivity="HIGH", budget="ANY")

    other = _headers(test_client, "recother@example.com")
    _profile(test_client, other, sensitivity="NONE", budget="ANY")
    body = test_client.get(ENDPOINT, headers=other).json()
    assert body["not_recommended"][0]["verdict"] == "OKAY"


# --- the cabinet -------------------------------------------------------------


def test_a_product_in_the_callers_cabinet_is_not_recommended(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        product = _product(db, "Owned Cleanser", [_reviewed(db, "Glycerin")])
        product_id = product.id

    headers = _headers(test_client, "recowned@example.com")
    _profile(test_client, headers, budget="ANY")
    assert test_client.post(
        "/api/v1/my-products", headers=headers, json={"product_id": product_id}
    ).status_code == 201

    body = test_client.get(ENDPOINT, headers=headers).json()
    assert body["recommendations"] == []
    assert body["not_recommended"][0]["reason_code"] == "ALREADY_OWNED"


def test_another_accounts_cabinet_is_never_read(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        product = _product(db, "Theirs", [_reviewed(db, "Glycerin")])
        product_id = product.id

    owner = _headers(test_client, "recowner2@example.com")
    _profile(test_client, owner, budget="ANY")
    test_client.post("/api/v1/my-products", headers=owner, json={"product_id": product_id})

    other = _headers(test_client, "recother2@example.com")
    _profile(test_client, other, budget="ANY")
    body = test_client.get(ENDPOINT, headers=other).json()
    assert [item["name"] for item in body["recommendations"]] == ["Theirs"]


# --- the budget --------------------------------------------------------------


def test_a_stated_budget_filters_the_list(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        _product(db, "Cheap", [glycerin], price=600.0, brand="A")
        _product(db, "Pricey", [glycerin], price=9000.0, brand="B")

    headers = _headers(test_client, "recbudget@example.com")
    _profile(test_client, headers, budget="UNDER_1500")
    body = test_client.get(ENDPOINT, headers=headers).json()

    assert [item["name"] for item in body["recommendations"]] == ["Cheap"]
    assert body["not_recommended"][0]["reason_code"] == "OVER_BUDGET"
    assert body["budget_state"] == "CEILING_APPLIED"
    assert body["budget_ceiling"] == 1500.0


def test_an_unstated_budget_is_reported_as_not_checked(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Pricey", [_reviewed(db, "Glycerin")], price=9000.0)

    headers = _headers(test_client, "recnobudget@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    assert body["budget_state"] == "NOT_STATED"
    assert any("price was not checked" in note for note in body["notes"])


# --- what the response must not carry ----------------------------------------


def test_the_response_carries_no_numeric_score(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recnoscore@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    forbidden = {"score", "rating", "rank", "confidence_score", "points", "percent"}
    assert forbidden.isdisjoint(body.keys())


def test_no_listed_product_carries_a_score(client) -> None:
    test_client, session_factory = client
    with session_factory() as db:
        _product(db, "Reviewed", [_reviewed(db, "Glycerin")])

    headers = _headers(test_client, "recnoscore2@example.com")
    _profile(test_client, headers, budget="ANY")
    body = test_client.get(ENDPOINT, headers=headers).json()
    entry = body["recommendations"][0]
    assert forbidden_keys().isdisjoint(entry.keys())


def forbidden_keys() -> set[str]:
    return {"score", "rating", "rank", "confidence_score", "points", "percent"}


def test_the_response_schema_rejects_a_score_field() -> None:
    payload = {
        "recommendations": [],
        "not_recommended": [],
        "unassessed_products": [],
        "totals": {},
        "budget_state": "NOT_STATED",
        "safety_notice": NOT_MEDICAL_ADVICE,
        "score": 0.9,
    }
    with pytest.raises(ValidationError):
        RecommendationResponse(**payload)


def test_the_response_carries_no_mock_or_result_source_field(client) -> None:
    """There is no model in this path, so a demo flag would be a claim about a
    computation that does not exist."""
    test_client, _ = client
    headers = _headers(test_client, "recnomock@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    assert "mock" not in body
    assert "is_mock" not in body
    assert "result_source" not in body
    assert "model_version" not in body


def test_the_safety_notice_is_always_present(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recnotice@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    assert body["safety_notice"] == NOT_MEDICAL_ADVICE
    assert "not medical advice" in body["safety_notice"].lower()


def test_the_missing_signals_are_always_returned(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recsignals@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    signals = {item["signal"]: item["reason"] for item in body["missing_signals"]}
    assert set(signals) == {"rating", "availability"}
    assert all(reason for reason in signals.values())


def test_the_availability_signal_names_the_unapproved_listing_gap(client) -> None:
    """The reason is read from the system at request time, so it says what is
    actually true rather than what was true when the code was written."""
    test_client, _ = client
    headers = _headers(test_client, "reclisting@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    reason = next(
        item["reason"] for item in body["missing_signals"] if item["signal"] == "availability"
    )
    assert "PENDING_REVIEW" in reason


def test_the_order_is_declared_not_to_be_a_ranking(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recorder@example.com")
    body = test_client.get(ENDPOINT, headers=headers).json()
    assert any("not ranked by quality" in note for note in body["notes"])


# --- persistence -------------------------------------------------------------


def test_nothing_is_persisted(client) -> None:
    """Counted rather than trusted."""
    test_client, session_factory = client
    headers = _headers(test_client, "recpersist@example.com")
    assert test_client.get(ENDPOINT, headers=headers).status_code == 200

    with session_factory() as db:
        for model in (SkinScan, ScanImage, AuditLog):
            assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__


def test_the_endpoint_does_not_change_the_callers_profile(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recunchanged@example.com")
    _profile(test_client, headers, sensitivity="HIGH", concerns=["acne"], budget="ANY")
    before = test_client.get("/api/v1/skin/profile", headers=headers).json()

    test_client.get(ENDPOINT, headers=headers)

    after = test_client.get("/api/v1/skin/profile", headers=headers).json()
    assert after["sensitivity_self_reported"] == before["sensitivity_self_reported"]
    assert after["primary_concerns"] == before["primary_concerns"]
    assert after["budget_range"] == before["budget_range"]


# --- the rate limit ----------------------------------------------------------


def test_the_recommendation_bucket_is_actually_called(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "recratelimit@example.com")

    limit, _window = ratelimit.LIMITS["product_recommendations"]
    for _ in range(limit):
        assert test_client.get(ENDPOINT, headers=headers).status_code == 200

    assert test_client.get(ENDPOINT, headers=headers).status_code == 429


def test_the_rate_limit_is_keyed_by_account(client) -> None:
    test_client, _ = client
    first = _headers(test_client, "recone@example.com")
    second = _headers(test_client, "rectwo@example.com")

    limit, _window = ratelimit.LIMITS["product_recommendations"]
    for _ in range(limit):
        test_client.get(ENDPOINT, headers=first)
    assert test_client.get(ENDPOINT, headers=first).status_code == 429
    assert test_client.get(ENDPOINT, headers=second).status_code == 200


def test_the_bucket_is_separate_from_suitability(client) -> None:
    """A user who has spent their recommendation allowance must not be refused a
    single-product suitability question for a reason that has nothing to do with it."""
    test_client, _ = client
    headers = _headers(test_client, "recseparate@example.com")

    limit, _window = ratelimit.LIMITS["product_recommendations"]
    for _ in range(limit):
        test_client.get(ENDPOINT, headers=headers)
    assert test_client.get(ENDPOINT, headers=headers).status_code == 429

    response = test_client.post(
        "/api/v1/products/suitability", headers=headers, json={"ingredients": ["Glycerin"]}
    )
    assert response.status_code == 200
