from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.db.models import Cart, CartItem, Order, OrderItem, Payment, Product
from backend.app.marketplace.payment import MockPaymentProvider


router = APIRouter(prefix="/api/v1/marketplace", tags=["marketplace"])


class CartItemRequest(BaseModel):
    product_id: str
    quantity: int = Field(ge=1, le=20)


def get_cart(user, db):
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


@router.get("/cart")
def cart(user: CurrentUser, db: DbSession):
    current = get_cart(user, db)
    items = db.scalars(select(CartItem).where(CartItem.cart_id == current.id)).all()
    return [{"id": item.id, "product_id": item.product_id, "quantity": item.quantity} for item in items]


@router.post("/cart/items")
def add_cart_item(payload: CartItemRequest, user: CurrentUser, db: DbSession):
    if db.get(Product, payload.product_id) is None:
        raise HTTPException(status_code=404, detail="Product not found")
    current = get_cart(user, db)
    item = db.scalar(select(CartItem).where(CartItem.cart_id == current.id, CartItem.product_id == payload.product_id))
    if item:
        item.quantity = min(20, item.quantity + payload.quantity)
    else:
        db.add(CartItem(cart_id=current.id, product_id=payload.product_id, quantity=payload.quantity))
    db.commit()
    return {"success": True}


@router.delete("/cart/items/{item_id}")
def delete_cart_item(item_id: str, user: CurrentUser, db: DbSession):
    current = get_cart(user, db)
    item = db.scalar(select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == current.id))
    if item is None:
        raise HTTPException(status_code=404, detail="Cart item not found")
    db.delete(item)
    db.commit()
    return {"success": True}


@router.post("/checkout")
def checkout(user: CurrentUser, db: DbSession):
    """Charge the cart and create the order.

    A cart item can point at a product row that no longer exists. `CartItem.product_id`
    cascades on delete and M1-6 turned `PRAGMA foreign_keys` on, so this cannot arise
    on a database created after that fix — but a database that predates it, or any
    write that bypasses the constraint, can still hold such a row. Before this was
    handled, `products[item.product_id]` raised `KeyError` and the request answered
    **500**, which told the caller nothing about what to do.

    **The decision is to refuse with 409 and name the items, not to drop them.**
    Dropping the item and checking out the rest would charge the caller for a basket
    different from the one they reviewed, and it would do so silently — the total on
    the confirmation screen would be lower than the total they approved, with no
    explanation of where the difference went. Refusing costs the caller one extra
    round trip and leaves them in control: `/cart` already shows such an item as
    "Not available" with a remove button, so the fix is theirs to make.

    The check is deliberately **before** `MockPaymentProvider().charge`. With a mock
    provider the ordering costs nothing, but the day a real provider is wired a check
    after the charge would have already taken the money.
    """
    current = get_cart(user, db)
    items = db.scalars(select(CartItem).where(CartItem.cart_id == current.id)).all()
    if not items:
        raise HTTPException(status_code=400, detail="Cart is empty")
    products = {product.id: product for product in db.scalars(select(Product).where(Product.id.in_([item.product_id for item in items]))).all()}
    missing = [item for item in items if item.product_id not in products]
    if missing:
        # The detail is a dict so the global handler can put the ids in `error.details`
        # and the message in `error.message`. Both id lists are sent: `cart_item_ids`
        # is what `DELETE /cart/items/{id}` needs, and `product_ids` is what the cart
        # page displays for an item it cannot name. The server has no name for a
        # product that does not exist, so an id is the most it can offer.
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Your cart contains products that are no longer available. Remove them to continue.",
                "cart_item_ids": [item.id for item in missing],
                "product_ids": [item.product_id for item in missing],
            },
        )
    total = sum((products[item.product_id].price or 0) * item.quantity for item in items)
    payment = MockPaymentProvider().charge(total)
    order = Order(user_id=user.id, status=payment.status, total=total)
    db.add(order)
    db.flush()
    for item in items:
        db.add(OrderItem(order_id=order.id, product_id=item.product_id, quantity=item.quantity, unit_price=products[item.product_id].price or 0))
    db.add(Payment(order_id=order.id, provider=payment.provider, status=payment.status, reference=payment.reference))
    for item in items:
        db.delete(item)
    db.commit()
    return {"order_id": order.id, "status": order.status, "total": order.total, "payment_provider": payment.provider, "payment_reference": payment.reference}


@router.get("/orders")
def orders(user: CurrentUser, db: DbSession):
    return [{"id": order.id, "status": order.status, "total": order.total, "created_at": order.created_at} for order in db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc())).all()]