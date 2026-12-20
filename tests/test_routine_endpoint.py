"""`GET /api/v1/routine` — the HTTP surface, and what it must not claim.

**1. Nothing is persisted.** A routine is derived from what the user owns, the
knowledge base and their own profile. Storing it would create a durable record of
what we told a named person to put on their skin, and would go stale the moment a
knowledge-base fact was corrected.

**2. No photograph is read and no model is called.** Every verdict comes from the
M3.7 rules over catalog ingredients, and the profile is self-reported. There is
no AI output in this response, so there is nothing to demo-flag — a `mock` or
`result_source` field would be a claim about a computation that does not exist.

**3. The response carries no score, rating, rank or frequency.** `extra="forbid"`
on every model means a future caller cannot add one next to the steps.

**4. Missing signals are returned.** A reader who is not told that feedback
adaptation and inferred skin type do not exist will assume they were used.

**5. The verdicts come from the one implementation.** A product's verdict over
HTTP is the verdict M3.7 would give for the same ingredients and profile.

**6. Only the caller's own rows are read.** A routine is built from the caller's
own cabinet; another account's products never appear, and no request parameter
selects a different user.
"""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from backend.app.api.routine import NOT_MEDICAL_ADVICE, RoutineResponse
from backend.app.db.models import (
    AuditLog,
    Brand,
    Ingredient,
    IngredientRule,
    OwnedProduct,
    Product,
    ProductCategory,
    ProductIngredient,
    ScanImage,
    SkinProfile,
    SkinScan,
)

PASSWORD = "password123"
ENDPOINT = "/api/v1/routine"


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
        price=500.0,
    )
    db.add(product)
    db.flush()
    for ingredient in ingredients:
        db.add(ProductIngredient(product_id=product.id, ingredient_id=ingredient.id))
    db.commit()
    return product


def _own(test_client, headers, product: Product, *, expiry: date | None = None) -> str:
    response = test_client.post(
        "/api/v1/my-products",
        headers=headers,
        json={
            "product_id": product.id,
            "opened_at": None,
            "expiry_at": expiry.isoformat() if expiry else None,
            "favorite": False,
            "notes": None,
            "active": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _rule(
    db,
    a: Ingredient,
    b: Ingredient,
    *,
    code: str = "AVOID_LAYERING",
    source: str | None = "A reviewed reference",
    confidence: str = "MEDIUM",
) -> IngredientRule:
    row = IngredientRule(
        ingredient_a_id=a.id,
        ingredient_b_id=b.id,
        rule_code=code,
        notes="test rule",
        source=source,
        confidence=confidence,
    )
    db.add(row)
    db.commit()
    return row


# --- access ------------------------------------------------------------------


def test_a_routine_needs_a_token(client) -> None:
    test_client, _ = client
    assert test_client.get(ENDPOINT).status_code == 401


def test_a_signed_in_user_with_no_products_gets_an_empty_routine(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "routine-empty@example.com")

    response = test_client.get(ENDPOINT, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["morning"] == []
    assert body["evening"] == []
    assert body["unplaced_products"] == []


def test_the_response_says_it_is_not_medical_advice(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "routine-notice@example.com")

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["not_medical_advice"] == NOT_MEDICAL_ADVICE


# --- the central rule --------------------------------------------------------


def test_a_product_with_unreviewed_ingredients_is_not_placed(client) -> None:
    """The knowledge base ships empty, so this is what most users will see.

    The old placeholder placed these products with a fixed explanation and no
    checking at all, which told every user their routine was fine.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "routine-unreviewed@example.com")
    with session_factory() as db:
        ingredient = _ingredient(db, "Mystery Extract")
        product = _product(db, "Mystery Gel", [ingredient])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["morning"] == []
    assert body["evening"] == []
    assert body["unplaced_products"][0]["reason_code"] == "INSUFFICIENT_EVIDENCE"


def test_a_product_with_reviewed_ingredients_is_placed(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-placed@example.com")
    with session_factory() as db:
        ingredient = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [ingredient])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert [step["product_name"] for step in body["morning"]] == ["Gentle Cleanser"]
    assert body["unplaced_products"] == []


def test_an_avoid_verdict_is_not_placed(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-avoid@example.com")
    _profile(test_client, headers, sensitivity="HIGH")
    with session_factory() as db:
        ingredient = _reviewed(
            db, "Harsh Acid", irritancy="HIGH", sensitivity_flag="AVOID"
        )
        product = _product(db, "Harsh Gel", [ingredient])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["morning"] == []
    assert body["unplaced_products"][0]["reason_code"] == "AVOID_VERDICT"


def test_the_verdict_matches_the_suitability_endpoint(client) -> None:
    """The routine must not carry a second implementation of the rules."""
    test_client, session_factory = client
    headers = _headers(test_client, "routine-parity@example.com")
    _profile(test_client, headers, sensitivity="MODERATE", concerns=["acne"])
    with session_factory() as db:
        ingredient = _reviewed(
            db, "Waxy Ester", comedogenicity="HIGH", sensitivity_flag="CAUTION"
        )
        product = _product(db, "Rich Cream", [ingredient], role="MOISTURIZER")
        _own(test_client, headers, product)

    suitability = test_client.post(
        "/api/v1/products/suitability",
        headers=headers,
        json={"product_id": product.id},
    )
    assert suitability.status_code == 200, suitability.text
    expected = suitability.json()["verdict"]

    body = test_client.get(ENDPOINT, headers=headers).json()
    placed = body["morning"] + body["evening"]
    reported = body["unplaced_products"]
    observed = placed[0]["verdict"] if placed else reported[0]["verdict"]

    assert observed == expected


# --- ordering and periods ----------------------------------------------------


def test_steps_come_back_in_layer_order(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-order@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        zinc = _reviewed(db, "Zinc Oxide")
        sunscreen = _product(db, "Daily Sunscreen", [zinc], role="SUN_PROTECTION")
        cleanser = _product(db, "Gentle Cleanser", [glycerin], role="CLEANSER")
        _own(test_client, headers, sunscreen)
        _own(test_client, headers, cleanser)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert [step["role"] for step in body["morning"]] == ["CLEANSER", "SUN_PROTECTION"]


def test_sun_protection_never_appears_in_the_evening(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-spf@example.com")
    with session_factory() as db:
        zinc = _reviewed(db, "Zinc Oxide")
        sunscreen = _product(db, "Daily Sunscreen", [zinc], role="SUN_PROTECTION")
        _own(test_client, headers, sunscreen)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["evening"] == []
    assert len(body["morning"]) == 1


def test_an_exfoliant_carries_its_weekdays(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-weekly@example.com")
    with session_factory() as db:
        acid = _reviewed(db, "Glycolic Acid")
        exfoliant = _product(db, "Weekly Polish", [acid], role="EXFOLIANT")
        _own(test_client, headers, exfoliant)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["evening"][0]["weekdays"] == ["MONDAY", "THURSDAY"]


def test_a_daily_step_carries_no_weekdays(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-daily@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["morning"][0]["weekdays"] == []


# --- conflicts ---------------------------------------------------------------


def test_a_reviewed_conflict_blocks_the_later_step(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-conflict@example.com")
    with session_factory() as db:
        retinol = _reviewed(db, "Retinol")
        acid = _reviewed(db, "Glycolic Acid")
        _rule(db, retinol, acid)
        serum = _product(db, "Retinol Serum", [retinol], role="SERUM")
        polish = _product(db, "Acid Polish", [acid], role="EXFOLIANT")
        _own(test_client, headers, serum)
        _own(test_client, headers, polish)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert len(body["enforced_conflicts"]) == 1
    blocked = [item for item in body["unplaced_products"] if item["reason_code"] == "REVIEWED_CONFLICT"]
    assert len(blocked) == 1
    assert blocked[0]["conflict"]["source"] == "A reviewed reference"


def test_an_unsourced_conflict_rule_enforces_nothing(client) -> None:
    """An unsourced rule must never stop a user layering two products they own."""
    test_client, session_factory = client
    headers = _headers(test_client, "routine-rumour@example.com")
    with session_factory() as db:
        retinol = _reviewed(db, "Retinol")
        acid = _reviewed(db, "Glycolic Acid")
        _rule(db, retinol, acid, source=None, confidence="UNKNOWN")
        serum = _product(db, "Retinol Serum", [retinol], role="SERUM")
        polish = _product(db, "Acid Polish", [acid], role="EXFOLIANT")
        _own(test_client, headers, serum)
        _own(test_client, headers, polish)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["enforced_conflicts"] == []
    assert len(body["unreviewed_conflicts"]) == 1
    assert body["unreviewed_conflicts"][0]["reviewed"] is False
    # Both products are placed. `SERUM` belongs in both periods, so this is three
    # steps from two products — asserting a step count of 2 would fail for the
    # wrong reason and would hide a real regression behind a coincidence.
    placed = body["morning"] + body["evening"]
    assert {step["product_name"] for step in placed} == {"Retinol Serum", "Acid Polish"}
    assert body["unplaced_products"] == []


def test_an_unreviewed_conflict_is_reported_not_hidden(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-reported@example.com")
    with session_factory() as db:
        retinol = _reviewed(db, "Retinol")
        acid = _reviewed(db, "Glycolic Acid")
        _rule(db, retinol, acid, source=None, confidence="UNKNOWN")
        serum = _product(db, "Retinol Serum", [retinol], role="SERUM")
        polish = _product(db, "Acid Polish", [acid], role="EXFOLIANT")
        _own(test_client, headers, serum)
        _own(test_client, headers, polish)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert any("no source or no stated confidence" in note for note in body["notes"])


def test_a_rule_about_somebody_elses_product_is_not_a_conflict(client) -> None:
    """A rule naming an ingredient nobody in this cabinet owns is not a conflict here."""
    test_client, session_factory = client
    headers = _headers(test_client, "routine-otherrule@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        retinol = _reviewed(db, "Retinol")
        acid = _reviewed(db, "Glycolic Acid")
        _rule(db, retinol, acid)
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert body["enforced_conflicts"] == []
    assert body["unreviewed_conflicts"] == []
    assert len(body["morning"]) == 1


# --- expiry ------------------------------------------------------------------


def test_an_expired_product_is_not_placed_when_a_date_is_supplied(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-expired@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Old Cleanser", [glycerin])
        _own(test_client, headers, product, expiry=date(2020, 1, 1))

    body = test_client.get(f"{ENDPOINT}?as_of=2026-12-20", headers=headers).json()

    assert body["morning"] == []
    assert body["unplaced_products"][0]["reason_code"] == "EXPIRED_PRODUCT"


def test_without_a_date_no_expiry_check_runs(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-nodate@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Old Cleanser", [glycerin])
        _own(test_client, headers, product, expiry=date(2020, 1, 1))

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert len(body["morning"]) == 1


def test_a_malformed_date_is_rejected(client) -> None:
    """A date the engine cannot compare must not be silently treated as today."""
    test_client, _ = client
    headers = _headers(test_client, "routine-baddate@example.com")

    response = test_client.get(f"{ENDPOINT}?as_of=not-a-date", headers=headers)

    assert response.status_code == 422


def test_an_over_long_date_is_rejected(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "routine-longdate@example.com")

    response = test_client.get(f"{ENDPOINT}?as_of={'2' * 40}", headers=headers)

    assert response.status_code == 422


# --- missing roles and signals ----------------------------------------------


def test_a_routine_with_no_sunscreen_reports_the_gap(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-gap@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert "SUN_PROTECTION" in body["missing_roles"]


def test_the_missing_role_note_is_not_a_sales_pitch(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-pitch@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    assert any("not a recommendation to buy" in note for note in body["notes"])


def test_the_missing_signals_are_returned(client) -> None:
    """A reader not told feedback adaptation does not exist will assume it ran."""
    test_client, _ = client
    headers = _headers(test_client, "routine-signals@example.com")

    body = test_client.get(ENDPOINT, headers=headers).json()

    signals = {item["signal"] for item in body["missing_signals"]}
    assert signals == {"feedback_adaptation", "skin_type"}
    for item in body["missing_signals"]:
        assert item["reason"]


def test_the_feedback_reason_names_the_absence(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "routine-feedback@example.com")

    body = test_client.get(ENDPOINT, headers=headers).json()
    feedback = next(
        item for item in body["missing_signals"] if item["signal"] == "feedback_adaptation"
    )

    assert "no table recording whether a step suited you" in feedback["reason"]


def test_the_skin_type_reason_says_the_classifier_abstains(client) -> None:
    test_client, _ = client
    headers = _headers(test_client, "routine-skintype@example.com")

    body = test_client.get(ENDPOINT, headers=headers).json()
    skin_type = next(item for item in body["missing_signals"] if item["signal"] == "skin_type")

    assert "abstains by default" in skin_type["reason"]


# --- isolation ---------------------------------------------------------------


def test_another_users_products_never_appear(client) -> None:
    test_client, session_factory = client
    mine = _headers(test_client, "routine-mine@example.com")
    theirs = _headers(test_client, "routine-theirs@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, theirs, product)

    body = test_client.get(ENDPOINT, headers=mine).json()

    assert body["morning"] == []
    assert body["unplaced_products"] == []


def test_the_endpoint_takes_no_user_id(client) -> None:
    """A `user_id` query parameter would be a way to read another cabinet."""
    test_client, _ = client
    headers = _headers(test_client, "routine-nouserid@example.com")

    response = test_client.get(f"{ENDPOINT}?user_id=someone-else", headers=headers)

    assert response.status_code == 200
    assert response.json()["morning"] == []


def test_an_inactive_product_is_not_in_the_routine(client) -> None:
    """A product the user switched off is not in their routine.

    `active` is flipped directly in the database because there is no endpoint
    that sets it — `POST /my-products` creates the row and `DELETE` removes it.
    An earlier version of this test tried `PATCH /my-products/{id}`, which
    answers 405; the test tolerated that and then asserted nothing at all, so it
    would have passed with the `active` filter removed entirely.
    """
    test_client, session_factory = client
    headers = _headers(test_client, "routine-inactive@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        owned_id = _own(test_client, headers, product)

    # Sanity: it is placed while active, so the assertion below cannot pass
    # because the product was never readable in the first place.
    assert len(test_client.get(ENDPOINT, headers=headers).json()["morning"]) == 1

    with session_factory() as db:
        owned = db.get(OwnedProduct, owned_id)
        owned.active = False
        db.commit()

    body = test_client.get(ENDPOINT, headers=headers).json()
    assert body["morning"] == []
    assert body["unplaced_products"] == []


# --- the response shape ------------------------------------------------------


def test_the_response_carries_no_score_rating_or_frequency(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-noscores@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    body = test_client.get(ENDPOINT, headers=headers).json()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in {
                    "score",
                    "rank",
                    "rating",
                    "percent",
                    "weight",
                    "frequency",
                    "times_per_week",
                    "match_score",
                }, key
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(body)


def test_the_response_carries_no_mock_or_result_source_field(client) -> None:
    """There is no AI output here, so a demo flag would claim a computation that
    does not exist."""
    test_client, _ = client
    headers = _headers(test_client, "routine-nomock@example.com")

    body = test_client.get(ENDPOINT, headers=headers).json()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in {"mock", "result_source", "model_version", "model_name"}, key
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(body)


def test_the_response_model_forbids_an_unknown_field() -> None:
    """`extra="forbid"` is what stops a future caller adding a score next to the steps."""
    with pytest.raises(ValidationError):
        RoutineResponse(
            morning=[],
            evening=[],
            unplaced_products=[],
            enforced_conflicts=[],
            unreviewed_conflicts=[],
            missing_roles=[],
            missing_signals=[],
            notes=[],
            not_medical_advice=NOT_MEDICAL_ADVICE,
            score=1.0,
        )


def test_every_unplaced_product_carries_a_reason_code(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-codes@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        roleless = _product(db, "Roleless Gel", [glycerin], role=None)
        unknown = _product(db, "Unknown Gel", [_ingredient(db, "Mystery Extract")])
        _own(test_client, headers, roleless)
        _own(test_client, headers, unknown)

    body = test_client.get(ENDPOINT, headers=headers).json()

    codes = {item["reason_code"] for item in body["unplaced_products"]}
    assert codes == {"NO_ROLE_RECORDED", "INSUFFICIENT_EVIDENCE"}
    for item in body["unplaced_products"]:
        assert item["explanation"]


# --- persistence -------------------------------------------------------------


def test_nothing_is_persisted(client) -> None:
    """A routine is derived. Storing it would be a durable record of what we told
    a named person to put on their skin."""
    test_client, session_factory = client
    headers = _headers(test_client, "routine-persist@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        product = _product(db, "Gentle Cleanser", [glycerin])
        _own(test_client, headers, product)

    before = _counts(session_factory)
    test_client.get(ENDPOINT, headers=headers)
    after = _counts(session_factory)

    assert before == after


def test_no_audit_row_is_written(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-audit@example.com")

    test_client.get(ENDPOINT, headers=headers)

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_no_scan_or_image_is_read(client) -> None:
    test_client, session_factory = client
    headers = _headers(test_client, "routine-noscans@example.com")

    test_client.get(ENDPOINT, headers=headers)

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(SkinScan)) == 0
        assert db.scalar(select(func.count()).select_from(ScanImage)) == 0


def _counts(session_factory) -> dict[str, int]:
    with session_factory() as db:
        return {
            "owned": db.scalar(select(func.count()).select_from(OwnedProduct)),
            "products": db.scalar(select(func.count()).select_from(Product)),
            "profiles": db.scalar(select(func.count()).select_from(SkinProfile)),
            "scans": db.scalar(select(func.count()).select_from(SkinScan)),
        }


# --- determinism -------------------------------------------------------------


def test_two_requests_return_the_same_routine(client) -> None:
    """A routine that changed between two identical requests would be telling a
    user something different with no stated reason."""
    test_client, session_factory = client
    headers = _headers(test_client, "routine-determinism@example.com")
    with session_factory() as db:
        glycerin = _reviewed(db, "Glycerin")
        zinc = _reviewed(db, "Zinc Oxide")
        _own(test_client, headers, _product(db, "Gentle Cleanser", [glycerin]))
        _own(test_client, headers, _product(db, "Daily Sunscreen", [zinc], role="SUN_PROTECTION"))

    first = test_client.get(ENDPOINT, headers=headers).json()
    second = test_client.get(ENDPOINT, headers=headers).json()

    assert first == second
