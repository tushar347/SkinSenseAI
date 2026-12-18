from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.auth import roles_for
from backend.app.db.models import AuditLog, Dataset, ModelVersion, Product, SkinScan, User


router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def require_admin(user):
    if not roles_for(user).intersection({"ADMIN", "OWNER"}):
        raise HTTPException(status_code=403, detail="Admin permission required")


@router.get("/summary")
def summary(user: CurrentUser, db: DbSession):
    require_admin(user)
    return {"users": db.scalar(select(func.count()).select_from(User)), "scans": db.scalar(select(func.count()).select_from(SkinScan)), "quality_rejections": db.scalar(select(func.count()).select_from(SkinScan).where(SkinScan.status == "QUALITY_REJECTED")), "abstentions": db.scalar(select(func.count()).select_from(SkinScan).where(SkinScan.status == "UNCERTAIN")), "products": db.scalar(select(func.count()).select_from(Product)), "datasets": db.scalar(select(func.count()).select_from(Dataset)), "models": db.scalar(select(func.count()).select_from(ModelVersion))}


@router.get("/users")
def users(user: CurrentUser, db: DbSession):
    require_admin(user)
    return [{"id": item.id, "email": item.email, "is_active": item.is_active, "created_at": item.created_at} for item in db.scalars(select(User).order_by(User.created_at.desc())).all()]


@router.get("/products")
def products(user: CurrentUser, db: DbSession):
    require_admin(user)
    return db.scalars(select(Product).order_by(Product.created_at.desc())).all()


@router.get("/datasets")
def datasets(user: CurrentUser, db: DbSession):
    require_admin(user)
    return db.scalars(select(Dataset).order_by(Dataset.name)).all()


@router.get("/models")
def models(user: CurrentUser, db: DbSession):
    require_admin(user)
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.get("/audit")
def audit(user: CurrentUser, db: DbSession):
    require_admin(user)
    return db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc())).all()