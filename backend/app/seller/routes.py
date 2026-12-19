from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.rbac import SellerUser
from backend.app.db.models import Product, Seller, SellerProduct


router = APIRouter(prefix="/api/v1/seller", tags=["seller"])


class SellerApplication(BaseModel):
    business_name: str = Field(min_length=2, max_length=180)


class ListingRequest(BaseModel):
    product_id: str
    stock: int = Field(default=0, ge=0)


@router.get("/profile")
def seller_profile(user: SellerUser, db: DbSession):
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    return seller or {"status": "NOT_APPLIED"}


@router.get("/application")
def seller_application(user: CurrentUser, db: DbSession):
    """The caller's own seller application, whatever its status.

    This exists because `GET /profile` above is gated on `SellerUser`, and the
    role is only granted on **approval**. A customer who has applied and is
    still PENDING is therefore refused by `/profile` and cannot read the status
    of the application they just submitted — the page that asks them to wait
    cannot tell them what it is waiting for.

    The fix is a second endpoint rather than loosening `/profile`, because the
    two answer different questions:

    - `/profile` is the **seller's** view and is part of the role-gated surface
      the RBAC contract test drives. Relaxing it to `CurrentUser` would make
      every seller-only route's gate weaker by association and would change what
      `test_customer_is_refused_by_every_privileged_route` proves.
    - `/application` is the **applicant's** view. It requires authentication
      and returns only the caller's own row, so it grants no new capability: a
      caller can already read the same facts by attempting `POST /apply` and
      reading the 409.

    `POST /apply` was already `CurrentUser`; this makes the read side match the
    write side, which is what the asymmetry actually was.
    """
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    if seller is None:
        return {"applied": False, "status": "NOT_APPLIED", "business_name": None, "created_at": None}
    return {
        "applied": True,
        "id": seller.id,
        "business_name": seller.business_name,
        "status": seller.status,
        "created_at": seller.created_at,
    }


@router.post("/apply", status_code=201)
def apply(payload: SellerApplication, user: CurrentUser, db: DbSession):
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    if seller:
        raise HTTPException(status_code=409, detail="Seller application already exists")
    seller = Seller(user_id=user.id, business_name=payload.business_name, status="PENDING")
    db.add(seller)
    db.commit()
    db.refresh(seller)
    return seller


@router.get("/products")
def seller_products(user: SellerUser, db: DbSession):
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    if not seller:
        return []
    return db.scalars(select(SellerProduct).where(SellerProduct.seller_id == seller.id)).all()


@router.post("/products", status_code=201)
def add_listing(payload: ListingRequest, user: SellerUser, db: DbSession):
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    if seller is None or seller.status != "APPROVED":
        raise HTTPException(status_code=403, detail="Seller approval is required before listing products")
    if db.get(Product, payload.product_id) is None:
        raise HTTPException(status_code=404, detail="Product not found")
    listing = SellerProduct(seller_id=seller.id, product_id=payload.product_id, stock=payload.stock, status="PENDING_REVIEW")
    db.add(listing)
    db.commit()
    db.refresh(listing)
    return listing