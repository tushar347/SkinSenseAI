from pathlib import Path

from scripts.validate_manifests import validate_manifest_dir


def test_preserved_manifests_have_no_split_leakage() -> None:
    issues = validate_manifest_dir(Path(__file__).parents[1] / "manifests")
    assert issues == []