#!/usr/bin/env python3
"""Validate SkinDisNet split boundaries without requiring raw image files."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def validate_manifest_dir(manifest_dir: Path) -> list[str]:
    split_rows = {
        split: read_rows(manifest_dir / f"skindisnet_{split}_manifest.csv")
        for split in ("train", "val", "test")
    }
    issues: list[str] = []
    paths: dict[str, str] = {}
    families: dict[str, set[str]] = defaultdict(set)

    for split, rows in split_rows.items():
        for row in rows:
            sample_id = row["sample_id"]
            filename = row["filename"]
            if filename in paths and paths[filename] != split:
                issues.append(f"PATH_CROSSES_SPLITS:{filename}:{paths[filename]}:{split}")
            paths[filename] = split

            if row["is_augmented"] == "1" and split != "train":
                issues.append(f"AUGMENTATION_OUTSIDE_TRAIN:{sample_id}:{split}")

            family = row["augmentation_parent_id"] or sample_id
            families[family].add(split)

    for family, splits in families.items():
        if len(splits) > 1:
            issues.append(f"IMAGE_FAMILY_CROSSES_SPLITS:{family}:{','.join(sorted(splits))}")
    return sorted(set(issues))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-dir", default="manifests", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    issues = validate_manifest_dir(args.manifest_dir)
    result = {"valid": not issues, "issue_count": len(issues), "issues": issues}
    output = json.dumps(result, indent=2)
    if args.report:
        args.report.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())