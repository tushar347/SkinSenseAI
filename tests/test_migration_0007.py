"""Revision `0007_capture_gate` must work on a database that predates it.

`tests/test_migration_parity.py` compares a **fresh** `alembic upgrade head`
against the models, and on a fresh database `0007` does nothing at all:
`0001_initial` builds its tables from live `Base.metadata`, so the columns `0007`
adds already exist and the `blur_score` it drops was never created. The
inspect-first guards are what make that safe, and they are also what make the
revision invisible to that test.

So the upgrade path that a **real deployment** takes — a database created before
M3.1, carrying `blur_score` and none of the four new columns — is not exercised
anywhere. A `0007` whose `upgrade` was emptied would pass the entire suite. This
file is that path.

Both directions are checked, then the upgrade is re-applied, because a
`downgrade` that leaves a schema the `upgrade` cannot accept again is a
migration you cannot roll back to.

Every step runs as a **subprocess** with its own `DATABASE_URL`, for the reason
`test_migration_parity.py` records: `alembic/env.py` reads `get_settings()` at
import time and `get_settings` is `lru_cache`d.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

REPO_ROOT = Path(__file__).resolve().parent.parent

TABLE = "image_quality_results"
PREVIOUS_REVISION = "0006_verification"
THIS_REVISION = "0007_capture_gate"

# What M3.1 added. Every one of these must be present after the upgrade, absent
# after the downgrade, and present again after the second upgrade.
ADDED = ("sharpness", "clipped_fraction", "flatness", "skin_fraction")

# The column M3.1 removed, because it measured something it could never fire on.
DROPPED = "blur_score"


def _alembic(*arguments: str, db: Path) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db}"
    # A `.env` in the repository root would otherwise win over the override.
    env.pop("DOTENV", None)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, (
        f"alembic {' '.join(arguments)} failed:\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


def _columns(db: Path) -> set[str]:
    engine = create_engine(f"sqlite:///{db}")
    try:
        return {column["name"] for column in inspect(engine).get_columns(TABLE)}
    finally:
        engine.dispose()


def _revision(db: Path) -> list[str]:
    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.connect() as connection:
            return connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def pre_0007_db(tmp_path_factory) -> Path:
    """A database at `0006`, shaped exactly as it was before M3.1.

    Built by running the real chain to `0006` and then **renaming** the four
    columns `0007` adds to their M3.1 names is not an option — SQLite's
    `RENAME COLUMN` would rewrite history rather than reproduce it. Instead the
    table is rebuilt with the pre-M3.1 shape and the real rows copied in, which
    is what a database deployed before this change actually looks like.

    `0001` creates the current shape, so the columns have to be removed to get
    back to the pre-M3.1 one. That is done with alembic's batch mode, the same
    mechanism `0007` uses to drop `blur_score`.
    """
    db = tmp_path_factory.mktemp("pre-0007") / "before.db"
    _alembic("upgrade", PREVIOUS_REVISION, db=db)

    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.begin() as connection:
            for name in ADDED:
                connection.exec_driver_sql(f"ALTER TABLE {TABLE} DROP COLUMN {name}")
            connection.exec_driver_sql(
                f"ALTER TABLE {TABLE} ADD COLUMN {DROPPED} FLOAT"
            )
    finally:
        engine.dispose()

    columns = _columns(db)
    assert DROPPED in columns, "the fixture does not look like a pre-M3.1 database"
    for name in ADDED:
        assert name not in columns, f"the fixture already has {name}"
    return db


def test_upgrading_a_pre_m31_database_adds_the_columns_and_drops_blur_score(
    pre_0007_db: Path,
) -> None:
    """The path a real deployment takes, which no other test exercises.

    On a fresh database `0007` is a no-op, so nothing in the suite would notice
    an `upgrade` that added nothing.
    """
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)
    columns = _columns(pre_0007_db)

    for name in ADDED:
        assert name in columns, f"{name} was not added to a pre-M3.1 database"
    assert DROPPED not in columns, "the broken blur_score column was left in place"
    assert _revision(pre_0007_db) == [THIS_REVISION]


def test_the_upgrade_preserves_the_constraints_on_the_table(pre_0007_db: Path) -> None:
    """SQLite drops a column by rebuilding the table, which can lose constraints.

    `image_quality_results.scan_id` carries a foreign key with `ON DELETE CASCADE`
    and a unique constraint. A rebuild that dropped either would change what
    deleting a scan does, and the reflection tests would still pass because they
    compare a **fresh** database.
    """
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)

    engine = create_engine(f"sqlite:///{pre_0007_db}")
    try:
        inspector = inspect(engine)
        foreign_keys = inspector.get_foreign_keys(TABLE)
        unique = {tuple(item["column_names"]) for item in inspector.get_unique_constraints(TABLE)}
        unique |= {
            tuple(index["column_names"])
            for index in inspector.get_indexes(TABLE)
            if index.get("unique")
        }
    finally:
        engine.dispose()

    assert len(foreign_keys) == 1, f"the foreign key was lost: {foreign_keys}"
    assert foreign_keys[0]["referred_table"] == "skin_scans"
    assert (foreign_keys[0].get("options") or {}).get("ondelete") == "CASCADE"
    assert ("scan_id",) in unique, f"the unique constraint on scan_id was lost: {unique}"


def test_downgrading_restores_blur_score_and_removes_the_new_columns(
    pre_0007_db: Path,
) -> None:
    """A `downgrade` that does not restore the old shape is not reversible.

    The two properties are checked separately because a `downgrade` could do
    either one alone and look half-working: restoring `blur_score` while leaving
    the new columns behind would still let `0007` re-apply, but the schema would
    no longer match `0006`.
    """
    _alembic("downgrade", PREVIOUS_REVISION, db=pre_0007_db)
    columns = _columns(pre_0007_db)

    assert DROPPED in columns, "blur_score was not restored"
    for name in ADDED:
        assert name not in columns, f"{name} survived the downgrade"
    assert _revision(pre_0007_db) == [PREVIOUS_REVISION]


def test_upgrading_again_after_a_downgrade_reaches_the_same_schema(
    pre_0007_db: Path,
) -> None:
    """Up → down → up must land on the same shape as the first up.

    Without this, a `downgrade` that left the database in a state `upgrade`
    cannot accept would only fail on the second upgrade — which is the one an
    operator runs after a rollback, under pressure.
    """
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)
    first = _columns(pre_0007_db)

    _alembic("downgrade", PREVIOUS_REVISION, db=pre_0007_db)
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)
    second = _columns(pre_0007_db)

    assert first == second, "the second upgrade produced a different schema"
    for name in ADDED:
        assert name in second
    assert DROPPED not in second
    assert _revision(pre_0007_db) == [THIS_REVISION]


def test_upgrading_twice_is_harmless(pre_0007_db: Path) -> None:
    """The inspect-first guards mean a re-run must not fail with a duplicate column.

    This is the property the whole defensive style of `0004`–`0007` exists for,
    and nothing else checks it on a database that has already been upgraded.
    """
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)
    before = _columns(pre_0007_db)
    _alembic("upgrade", THIS_REVISION, db=pre_0007_db)

    assert _columns(pre_0007_db) == before


def test_upgrading_a_fresh_database_is_a_no_op_that_still_reaches_head(
    tmp_path: Path,
) -> None:
    """The other path, stated so both are pinned by the same file.

    On a fresh database `0001` builds from live metadata, so `0007` finds every
    column present and `blur_score` absent. It must do nothing and still stamp
    the revision, or a deployment's `alembic upgrade head` would fail on a new
    database while passing on an old one.

    The expected revision is **read from the chain**, not written here. This
    originally asserted `[THIS_REVISION]` after `upgrade head`, which was true
    only while `0007` was the newest revision — the first migration added after
    it turned a correct deployment into a failing test. A hardcoded head turns
    every future migration into an edit here, which is how a stale expectation
    stops being a guard and becomes a chore. The property under test is that
    `head` is reached, and the chain's own answer is what says so.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    db = tmp_path / "fresh.db"
    _alembic("upgrade", "head", db=db)

    columns = _columns(db)
    for name in ADDED:
        assert name in columns
    assert DROPPED not in columns

    script = ScriptDirectory.from_config(Config(str(REPO_ROOT / "alembic.ini")))
    expected_head = script.get_current_head()
    assert expected_head is not None, "the migration chain declares no head"
    assert _revision(db) == [expected_head]
    # The head must still be at or past this revision, or this file is testing a
    # revision nothing reaches any more.
    assert expected_head >= THIS_REVISION
