from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from backend.app.api.audit import record as record_audit
from backend.app.api.deps import DbSession
from backend.app.api.rbac import AdminUser, ResearchUser
from backend.app.api.schemas import ModelVersionResponse
from backend.app.db.models import ModelVersion


router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("", response_model=list[ModelVersionResponse])
def list_models(user: ResearchUser, db: DbSession):
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.post("/{model_id}/activate", response_model=ModelVersionResponse)
def activate_model(model_id: str, user: AdminUser, db: DbSession):
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    for active in db.scalars(select(ModelVersion).where(ModelVersion.status == "ACTIVE", ModelVersion.name == model.name)).all():
        active.status = "RETIRED"
    model.status = "ACTIVE"
    record_audit(
        db,
        action="MODEL_ACTIVATED",
        actor_user_id=user.id,
        entity_type="model_version",
        entity_id=model.id,
        details={"name": model.name, "version": model.version},
    )
    db.commit()
    db.refresh(model)
    return model


@router.post("/{model_id}/retire", response_model=ModelVersionResponse)
def retire_model(model_id: str, user: AdminUser, db: DbSession):
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    model.status = "RETIRED"
    record_audit(
        db,
        action="MODEL_RETIRED",
        actor_user_id=user.id,
        entity_type="model_version",
        entity_id=model.id,
        details={"name": model.name, "version": model.version},
    )
    db.commit()
    db.refresh(model)
    return model


@router.post("/{model_id}/candidate", response_model=ModelVersionResponse)
def promote_candidate(model_id: str, user: AdminUser, db: DbSession):
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    if model.status != "EXPERIMENTAL":
        raise HTTPException(status_code=409, detail="Only experimental models can be promoted to candidate")
    model.status = "CANDIDATE"
    record_audit(
        db,
        action="MODEL_REGISTERED",
        actor_user_id=user.id,
        entity_type="model_version",
        entity_id=model.id,
        details={"status": "CANDIDATE", "name": model.name, "version": model.version},
    )
    db.commit()
    db.refresh(model)
    return model
