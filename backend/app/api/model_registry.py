from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.schemas import ModelVersionResponse
from backend.app.auth import roles_for
from backend.app.db.models import AuditLog, ModelVersion


router = APIRouter(prefix="/api/v1/models", tags=["models"])


def require_admin(user):
    if not roles_for(user).intersection({"ADMIN", "OWNER"}):
        raise HTTPException(status_code=403, detail="Admin permission required")


@router.get("", response_model=list[ModelVersionResponse])
def list_models(user: CurrentUser, db: DbSession):
    if not roles_for(user).intersection({"RESEARCHER", "ADMIN", "OWNER"}):
        raise HTTPException(status_code=403, detail="Research permission required")
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.post("/{model_id}/activate", response_model=ModelVersionResponse)
def activate_model(model_id: str, user: CurrentUser, db: DbSession):
    require_admin(user)
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    for active in db.scalars(select(ModelVersion).where(ModelVersion.status == "ACTIVE", ModelVersion.name == model.name)).all():
        active.status = "RETIRED"
    model.status = "ACTIVE"
    db.add(AuditLog(actor_user_id=user.id, action="MODEL_ACTIVATED", entity_type="model_version", entity_id=model.id, details={"name": model.name, "version": model.version}))
    db.commit()
    db.refresh(model)
    return model


@router.post("/{model_id}/retire", response_model=ModelVersionResponse)
def retire_model(model_id: str, user: CurrentUser, db: DbSession):
    require_admin(user)
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    model.status = "RETIRED"
    db.add(AuditLog(actor_user_id=user.id, action="MODEL_RETIRED", entity_type="model_version", entity_id=model.id, details={"name": model.name, "version": model.version}))
    db.commit()
    db.refresh(model)
    return model


@router.post("/{model_id}/candidate", response_model=ModelVersionResponse)
def promote_candidate(model_id: str, user: CurrentUser, db: DbSession):
    require_admin(user)
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    if model.status != "EXPERIMENTAL":
        raise HTTPException(status_code=409, detail="Only experimental models can be promoted to candidate")
    model.status = "CANDIDATE"
    db.add(AuditLog(actor_user_id=user.id, action="MODEL_REGISTERED", entity_type="model_version", entity_id=model.id, details={"status": "CANDIDATE", "name": model.name, "version": model.version}))
    db.commit()
    db.refresh(model)
    return model