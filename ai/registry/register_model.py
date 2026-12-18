import argparse
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from backend.app.db.models import ModelVersion
from backend.app.db.session import SessionLocal


def register_model(model_directory: Path) -> str:
    metadata = json.loads((model_directory / "model_metadata.json").read_text(encoding="utf-8"))
    metrics_path = model_directory / "metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.is_file() else {}
    classes = json.loads((model_directory / "class_map.json").read_text(encoding="utf-8")) if (model_directory / "class_map.json").is_file() else {}
    with SessionLocal() as db:
        existing = db.scalar(select(ModelVersion).where(ModelVersion.name == metadata["model_name"], ModelVersion.version == metadata["version"]))
        if existing:
            return existing.id
        model = ModelVersion(id=str(uuid4()), name=metadata["model_name"], version=metadata["version"], architecture=metadata["architecture"], dataset=metadata["dataset_name"], checkpoint_path=str(model_directory / "model.pt"), class_map=classes, metrics=metrics, status="EXPERIMENTAL")
        db.add(model)
        db.commit()
        return model.id


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model_directory", type=Path)
    args = parser.parse_args()
    print(register_model(args.model_directory))