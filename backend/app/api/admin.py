from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from backend.app.api.audit import record as record_audit
from backend.app.api.deps import DbSession
from backend.app.api.rbac import ROLE_SELLER, AdminUser
from backend.app.auth import assign_role
from backend.app.db.models import AuditLog, Dataset, ModelVersion, Product, Seller, SkinScan, User


router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class SellerDecision(BaseModel):
    reason: str = Field(default="", max_length=500)


@router.get("/summary")
def summary(user: AdminUser, db: DbSession):
    return {"users": db.scalar(select(func.count()).select_from(User)), "scans": db.scalar(select(func.count()).select_from(SkinScan)), "quality_rejections": db.scalar(select(func.count()).select_from(SkinScan).where(SkinScan.status == "QUALITY_REJECTED")), "abstentions": db.scalar(select(func.count()).select_from(SkinScan).where(SkinScan.status == "UNCERTAIN")), "products": db.scalar(select(func.count()).select_from(Product)), "datasets": db.scalar(select(func.count()).select_from(Dataset)), "models": db.scalar(select(func.count()).select_from(ModelVersion))}


@router.get("/users")
def users(user: AdminUser, db: DbSession):
    return [{"id": item.id, "email": item.email, "is_active": item.is_active, "created_at": item.created_at} for item in db.scalars(select(User).order_by(User.created_at.desc())).all()]


@router.get("/products")
def products(user: AdminUser, db: DbSession):
    return db.scalars(select(Product).order_by(Product.created_at.desc())).all()


@router.get("/datasets")
def datasets(user: AdminUser, db: DbSession):
    return db.scalars(select(Dataset).order_by(Dataset.name)).all()


@router.get("/models")
def models(user: AdminUser, db: DbSession):
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.get("/audit")
def audit(user: AdminUser, db: DbSession):
    return db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc())).all()


@router.get("/sellers")
def sellers(user: AdminUser, db: DbSession):
    return db.scalars(select(Seller).order_by(Seller.created_at.desc())).all()


def _decide(db, admin: User, seller_id: str, decision: str, reason: str):
    """Approve or reject one seller application, granting or withholding the role.

    The `SELLER` role is what actually lets an account list products, so granting
    it is the decision being made here and it is recorded as one. A rejection
    never removes a role the account already holds: an admin who already has
    `SELLER` and applies again under the same account keeps it.
    """
    seller = db.get(Seller, seller_id)
    if seller is None:
        # 404 rather than 403: an id that does not exist must not be
        # distinguishable from one the caller may not see.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller application not found")
    applicant = db.get(User, seller.user_id)
    if applicant is None:  # pragma: no cover - the foreign key prevents this
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller application not found")

    seller.status = decision
    if decision == "APPROVED":
        assign_role(db, applicant, ROLE_SELLER)
    record_audit(
        db,
        action="SELLER_APPROVED" if decision == "APPROVED" else "SELLER_REJECTED",
        actor_user_id=admin.id,
        entity_type="seller",
        entity_id=seller.id,
        details={"reason": reason, "business_name": seller.business_name},
    )
    db.commit()
    db.refresh(seller)
    return seller


@router.post("/sellers/{seller_id}/approve")
def approve_seller(seller_id: str, payload: SellerDecision, user: AdminUser, db: DbSession):
    return _decide(db, user, seller_id, "APPROVED", payload.reason)


@router.post("/sellers/{seller_id}/reject")
def reject_seller(seller_id: str, payload: SellerDecision, user: AdminUser, db: DbSession):
    return _decide(db, user, seller_id, "REJECTED", payload.reason)
