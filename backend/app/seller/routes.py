from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.auth import roles_for
from backend.app.db.models import Product, Seller, SellerProduct


router = APIRouter(prefix="/api/v1/seller", tags=["seller"])


class SellerApplication(BaseModel):
    business_name: str = Field(min_length=2, max_length=180)


class ListingRequest(BaseModel):
    product_id: str
    stock: int = Field(default=0, ge=0)


def require_seller(user):
    if not roles_for(user).intersection({"SELLER", "ADMIN", "OWNER"}):
        raise HTTPException(status_code=403, detail="Seller permission required")


@router.get("/profile")
def seller_profile(user: CurrentUser, db: DbSession):
    require_seller(user)
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    return seller or {"status": "NOT_APPLIED"}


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
def seller_products(user: CurrentUser, db: DbSession):
    require_seller(user)
    seller = db.scalar(select(Seller).where(Seller.user_id == user.id))
    if not seller:
        return []
    return db.scalars(select(SellerProduct).where(SellerProduct.seller_id == seller.id)).all()


@router.post("/products", status_code=201)
def add_listing(payload: ListingRequest, user: CurrentUser, db: DbSession):
    require_seller(user)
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