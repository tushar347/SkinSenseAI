from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ai.evaluation.gate import evaluate as evaluate_gate
from ai.inference.service import clear_predictor_cache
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
    """Put one model version into service, but only if it passes the release gate.

    Activation is the single action that lets a scan answer `is_mock: false`, so
    it is where the M3 guarantee is enforced: until a model passes
    `config/eval_gates.yaml`, no AI result may be presented as real. Before this
    check existed, activation retired the previous ACTIVE row, set the status and
    committed — an admin could put an unevaluated checkpoint into service and
    every scan would answer as a real result.

    A refusal is **409**, not 403: the caller is an admin and is allowed to try;
    what is missing is the evaluation evidence. The failures are listed by name in
    the body so the owner can see which threshold or breakdown blocked it.
    """
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")

    decision = evaluate_gate(model.metrics)
    if not decision.passed:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "This model does not pass the release gate and cannot be activated.",
                "model_id": model.id,
                "failures": decision.reasons,
                "checks": [check.to_dict() for check in decision.checks],
            },
        )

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
    # A new ACTIVE row changes which source `resolve_model_source` picks, and the
    # predictor cache is keyed on that source. Without this the process keeps
    # serving whatever was resolved before the activation.
    clear_predictor_cache()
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
    clear_predictor_cache()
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
