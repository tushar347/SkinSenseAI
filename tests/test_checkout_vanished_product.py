"""Checkout when a cart item's product row is gone.

`CartItem.product_id` cascades on delete and M1-6 turned `PRAGMA foreign_keys` on,
so on a database created after that fix a deleted product takes its cart items with
it and this state cannot arise. It is still reachable on a database that predates
the fix, or through any write that bypasses the constraint, and the failure it used
to produce was a `KeyError` answered as **500** — a status that tells the caller
nothing about what to do.

The decision these tests pin: **refuse with 409 and name the items; do not drop
them.** Dropping the item and checking out the rest would charge the caller for a
basket different from the one they reviewed, and it would do so silently. `/cart`
already shows such an item as "Not available" with a remove button, so the caller
can fix it themselves.
"""

from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.app.db.models import Cart, CartItem, Order, OrderItem, Payment, Product, User

PASSWORD = "password123"


def _register(test_client, email: str) -> dict[str, str]:
    response = test_client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _csrf(test_client) -> dict[str, str]:
    """Cookie auth requires the double-submit header on an unsafe method.

    A bearer header would skip the check, but the web frontend authenticates by
    cookie, so the tests use the same path a browser does.
    """
    return {"X-CSRF-Token": test_client.cookies.get("skinsense_csrf")}


def _add_product(session_factory, name: str, price: float) -> str:
    with session_factory() as db:
        product = Product(name=name, price=price, verified=True)
        db.add(product)
        db.commit()
        db.refresh(product)
        return product.id


def _orphan_a_cart_item(
    session_factory, email: str, product_id: str, quantity: int = 2
) -> str:
    """Point one cart row at a product id that does not exist.

    This is the only way to create the bad state, and it has to be done on a raw
    DBAPI connection: `PRAGMA foreign_keys` is **a no-op inside a transaction**,
    and SQLAlchemy 2.0 opens one on the first `execute`, so setting it through the
    ORM session would silently leave enforcement on and the insert would be
    rejected. A test that could not reach the bad state would pass for the wrong
    reason.

    The pragma is per-connection, so it is switched back on before the connection
    goes back to the pool — otherwise a later request could inherit a connection
    with enforcement off.
    """
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None, f"no user {email}"
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
        if cart is None:
            cart = Cart(user_id=user.id)
            db.add(cart)
            db.commit()
            db.refresh(cart)
        cart_id = cart.id

    engine = session_factory.kw["bind"]
    raw = engine.raw_connection()
    item_id = str(uuid4())
    try:
        cursor = raw.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute(
            "INSERT INTO cart_items (id, cart_id, product_id, quantity) VALUES (?, ?, ?, ?)",
            (item_id, cart_id, product_id, quantity),
        )
        raw.commit()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    finally:
        raw.close()
    return item_id


def test_checkout_refuses_when_a_cart_item_has_no_product(client) -> None:
    """The 500 becomes a 409 that says what to do."""
    test_client, session_factory = client
    headers = _register(test_client, "orphan@example.com")
    _orphan_a_cart_item(session_factory, "orphan@example.com", "no-such-product")

    response = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )
    assert response.status_code == 409, response.text


def test_the_409_names_both_the_cart_item_and_the_product(client) -> None:
    """The caller needs the cart item id to remove it and the product id to show it.

    The server has no name for a product that does not exist, so an id is the most
    it can offer; the cart page resolves names against the catalog and shows
    "Not available" for this one.
    """
    test_client, session_factory = client
    headers = _register(test_client, "names@example.com")
    cart_item_id = _orphan_a_cart_item(
        session_factory, "names@example.com", "vanished-product"
    )

    body = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    ).json()

    assert body["error"]["details"]["cart_item_ids"] == [cart_item_id]
    assert body["error"]["details"]["product_ids"] == ["vanished-product"]
    assert "no longer available" in body["error"]["message"]


def test_a_refused_checkout_creates_no_order_and_takes_no_payment(client) -> None:
    """Refusing must leave nothing behind, or the refusal is not a refusal.

    An order row with no line items, or a payment row for a charge that never
    happened, would be worse than the 500: it would look like a real purchase in
    the caller's order history.
    """
    test_client, session_factory = client
    headers = _register(test_client, "nothing@example.com")
    _orphan_a_cart_item(session_factory, "nothing@example.com", "gone-product")

    test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )

    with session_factory() as db:
        assert db.query(Order).count() == 0
        assert db.query(OrderItem).count() == 0
        assert db.query(Payment).count() == 0


def test_a_refused_checkout_leaves_the_cart_untouched(client) -> None:
    """The caller must be able to see the problem and fix it themselves.

    Removing the item here would be the silent-drop behaviour the decision rejects,
    and it would mean the cart page could no longer show what went wrong.
    """
    test_client, session_factory = client
    headers = _register(test_client, "kept@example.com")
    cart_item_id = _orphan_a_cart_item(session_factory, "kept@example.com", "kept-product")

    test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )

    remaining = test_client.get("/api/v1/marketplace/cart", headers=headers).json()
    assert [item["id"] for item in remaining] == [cart_item_id]


def test_removing_the_orphan_lets_the_rest_of_the_cart_check_out(client) -> None:
    """The whole point of refusing: the caller fixes the cart and the order goes through.

    This is the test that would fail if the 409 were raised *after* the payment or
    after the order rows were written, because the retry would then find a cart that
    had already been partly consumed.
    """
    test_client, session_factory = client
    headers = _register(test_client, "recover@example.com")
    product_id = _add_product(session_factory, "Real Moisturizer", 450.0)
    added = test_client.post(
        "/api/v1/marketplace/cart/items",
        headers={**headers, **_csrf(test_client)},
        json={"product_id": product_id, "quantity": 2},
    )
    assert added.status_code == 200, added.text
    orphan_id = _orphan_a_cart_item(session_factory, "recover@example.com", "ghost-product")

    refused = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )
    assert refused.status_code == 409

    # httpx's `delete()` takes no `json=` kwarg, so the generic verb is used.
    removed = test_client.request(
        "DELETE",
        f"/api/v1/marketplace/cart/items/{orphan_id}",
        headers={**headers, **_csrf(test_client)},
    )
    assert removed.status_code == 200, removed.text

    placed = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )
    assert placed.status_code == 200, placed.text
    assert placed.json()["total"] == 900.0
    assert test_client.get("/api/v1/marketplace/cart", headers=headers).json() == []


def test_a_cart_of_only_available_products_still_checks_out(client) -> None:
    """The guard must not fire on a healthy cart.

    A check that refused everything would pass every other test in this file, so
    the ordinary path is asserted too.
    """
    test_client, session_factory = client
    headers = _register(test_client, "healthy@example.com")
    product_id = _add_product(session_factory, "Ordinary Cleanser", 300.0)
    test_client.post(
        "/api/v1/marketplace/cart/items",
        headers={**headers, **_csrf(test_client)},
        json={"product_id": product_id, "quantity": 1},
    )

    placed = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )
    assert placed.status_code == 200, placed.text
    assert placed.json()["total"] == 300.0


def test_an_empty_cart_still_answers_400_not_409(client) -> None:
    """The two refusals mean different things and must not collapse into one.

    400 "Cart is empty" means there is nothing to buy; 409 means there is something
    to buy but part of it is gone. A caller that treated them alike would show the
    wrong message.
    """
    test_client, _ = client
    headers = _register(test_client, "empty@example.com")

    response = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    )
    assert response.status_code == 400
    assert "empty" in response.json()["error"]["message"].lower()


def test_the_refusal_needs_authentication(client) -> None:
    """An anonymous caller must not learn that a cart exists, let alone what is in it."""
    test_client, _ = client
    _register(test_client, "anon@example.com")
    # Registering on a TestClient sets an httpOnly access cookie, so the jar has to
    # be cleared for the request to actually be anonymous.
    test_client.cookies.clear()

    response = test_client.post("/api/v1/marketplace/checkout")
    assert response.status_code == 401


@pytest.mark.parametrize("second_product_id", ["ghost-b", "ghost-c"])
def test_every_missing_item_is_listed_not_just_the_first(
    client, second_product_id: str
) -> None:
    """The details list every missing item, so the caller can fix the cart in one pass.

    Reporting only the first would make the caller remove it, retry, and be refused
    again — turning one round trip into as many as there are bad items.
    """
    test_client, session_factory = client
    email = f"multi-{second_product_id}@example.com"
    headers = _register(test_client, email)
    first = _orphan_a_cart_item(session_factory, email, "ghost-first", 1)
    second = _orphan_a_cart_item(session_factory, email, second_product_id, 3)

    body = test_client.post(
        "/api/v1/marketplace/checkout", headers={**headers, **_csrf(test_client)}
    ).json()

    assert sorted(body["error"]["details"]["cart_item_ids"]) == sorted([first, second])
    assert sorted(body["error"]["details"]["product_ids"]) == sorted(
        ["ghost-first", second_product_id]
    )
