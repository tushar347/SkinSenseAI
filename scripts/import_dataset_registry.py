#!/usr/bin/env python3
"""Import existing manifest/report metadata without copying dataset images."""

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from backend.app.db.models import Dataset, DatasetLicense, DatasetSample
from backend.app.db.session import SessionLocal


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def import_registry(root: Path) -> None:
    audit = json.loads((root / "reports" / "audit.json").read_text(encoding="utf-8"))
    manifest_rows = read_rows(root / "manifests" / "all_samples_manifest.csv")
    grouped: dict[str, list[dict[str, str]]] = {}
    for row in manifest_rows:
        grouped.setdefault(row["dataset_name"], []).append(row)

    with SessionLocal() as db:
        for name, rows in grouped.items():
            first = rows[0]
            dataset = db.scalar(select(Dataset).where(Dataset.name == name))
            if dataset is None:
                dataset = Dataset(name=name, version=first.get("dataset_id") or "unknown")
            dataset.license = first.get("license") or None
            dataset.research_allowed = first.get("research_use_allowed") == "1"
            dataset.commercial_training_allowed = first.get("commercial_training_allowed") == "1"
            dataset.redistribution_allowed = "redistribution" in (first.get("redistribution_policy") or "").lower() and "not" not in (first.get("redistribution_policy") or "").lower()
            dataset.sample_count = len(rows)
            dataset.source = "Existing manifests and reports"
            dataset.notes = first.get("notes") or "Imported from preserved repository metadata."
            db.add(dataset)
            db.flush()
            if db.scalar(select(DatasetLicense).where(DatasetLicense.dataset_id == dataset.id)) is None:
                db.add(DatasetLicense(dataset_id=dataset.id, license_name=dataset.license or "Unspecified"))
            existing_keys = {sample.sample_key for sample in db.scalars(select(DatasetSample).where(DatasetSample.dataset_id == dataset.id)).all()}
            for row in rows:
                if row["sample_id"] not in existing_keys:
                    db.add(DatasetSample(dataset_id=dataset.id, sample_key=row["sample_id"], split=row.get("recommended_split") or None, metadata_json={"filename": row.get("filename"), "is_augmented": row.get("is_augmented"), "augmentation_parent_id": row.get("augmentation_parent_id")}))
        db.commit()
    print(json.dumps({"datasets": sorted(grouped), "audit": audit}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("."))
    import_registry(parser.parse_args().root)