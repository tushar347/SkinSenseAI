from fastapi import APIRouter
from sqlalchemy import select

from backend.app.api.deps import DbSession
from backend.app.api.rbac import ResearchUser
from backend.app.api.schemas import DatasetResponse, ModelVersionResponse
from backend.app.db.models import Dataset, ModelVersion, ResearchExperiment


router = APIRouter(prefix="/api/v1/research", tags=["research"])


@router.get("/datasets", response_model=list[DatasetResponse])
def datasets(user: ResearchUser, db: DbSession):
    return db.scalars(select(Dataset).order_by(Dataset.name)).all()


@router.get("/models", response_model=list[ModelVersionResponse])
def models(user: ResearchUser, db: DbSession):
    return db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())).all()


@router.get("/experiments")
def experiments(user: ResearchUser, db: DbSession):
    return [{"id": experiment.id, "name": experiment.name, "dataset_id": experiment.dataset_id, "model_version_id": experiment.model_version_id, "metrics": experiment.metrics, "created_at": experiment.created_at} for experiment in db.scalars(select(ResearchExperiment).order_by(ResearchExperiment.created_at.desc())).all()]
