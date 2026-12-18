from fastapi import APIRouter
from sqlalchemy import select

from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.schemas import DatasetResponse, ModelVersionResponse
from backend.app.auth import roles_for
from backend.app.db.models import Dataset, ModelVersion, ResearchExperiment


router = APIRouter(prefix="/api/v1/research", tags=["research"])


def check_researcher(user):
    if not roles_for(user).intersection({"RESEARCHER", "ADMIN", "OWNER"}):
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="Research permission required")


@router.get("/datasets", response_model=list[DatasetResponse])
def datasets(user: CurrentUser, db: DbSession):
    check_researcher(user)
    return db.scalars(select(Dataset).order_by(Dataset.name)).all()


@router.get("/models", response_model=list[ModelVersionResponse])
def models(user: CurrentUser, db: DbSession):
    check_researcher(user)
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.get("/experiments")
def experiments(user: CurrentUser, db: DbSession):
    check_researcher(user)
    return [{"id": experiment.id, "name": experiment.name, "dataset_id": experiment.dataset_id, "model_version_id": experiment.model_version_id, "metrics": experiment.metrics, "created_at": experiment.created_at} for experiment in db.scalars(select(ResearchExperiment).order_by(ResearchExperiment.created_at.desc())).all()]