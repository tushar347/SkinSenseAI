"""A database built by the migrations must match one built from the models.

The two ways of creating a database are `Base.metadata.create_all`, which the
`client` fixture uses and which every test therefore runs against, and
`alembic upgrade head`, which is what a deployment runs. They are different code
paths, and nothing in the suite compared them. A model column that no migration
adds means the tests pass against a schema that production never gets — and the
failure appears on the first deploy, not in CI.

The comparison is by **reflection**, not by DDL text. Reflected types are
normalised to their base name (`VARCHAR(36)` and `String(36)` are the same
thing), because comparing rendered DDL would report differences that are only
differences in how SQLAlchemy spells a type for the dialect in use.

Revisions `0001_initial` and `0003_marketplace_community` build their tables
from live `Base.metadata` rather than naming columns, so on today's models this
test **cannot** fail for those tables — the two paths run the same code. That is
the point of the TODO in `alembic/README`: the day those migrations are
rewritten to be explicit, this test starts guarding them for real, and until
then it guards every table the other four revisions touch.

`alembic upgrade head` is run as a **subprocess** with its own `DATABASE_URL`.
`alembic/env.py` reads `get_settings()` at import time, and `get_settings` is
`lru_cache`d, so running the upgrade in-process would either use whatever
database the test session already configured or mutate global state that later
tests depend on.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from backend.app.db import models  # noqa: F401  — registers the tables
from backend.app.db.base import Base

REPO_ROOT = Path(__file__).resolve().parent.parent

# Alembic's own bookkeeping table, which no model describes.
ALEMBIC_TABLE = "alembic_version"


def _normalise(type_text: str) -> str:
    """Reduce a reflected or declared type to a comparable form.

    `String(length=36)` renders as `VARCHAR(36)` and `DateTime(timezone=True)`
    as `DATETIME`, so the base name has to be extracted before the two can be
    compared at all. The **length is kept**, because it is not cosmetic: a
    migration that created `storage_key` as `VARCHAR(200)` where the model says
    `String(500)` would silently truncate a real object-store key, and every
    other column comparison here would still pass. A first draft collapsed the
    length away and mutation testing caught it — see `M5` in PROGRESS.md.

    The dialect also renders `Text()` as `TEXT` and `String()` without a length
    as `VARCHAR`, so those two are deliberately *not* treated as equal.
    """
    lowered = type_text.lower().replace(" ", "")
    for base, spellings in (
        ("datetime", ("datetime", "timestamp")),
        ("varchar", ("varchar", "string")),
        ("integer", ("integer", "int")),
        ("boolean", ("boolean", "bool")),
        ("float", ("float", "real")),
        ("json", ("json",)),
        ("text", ("text",)),
    ):
        if any(spelling in lowered for spelling in spellings):
            # Keep a parenthesised length if there is one; drop everything else
            # that the dialect appends (timezone flags, collation, unsigned).
            if "(" in lowered and base in ("varchar", "integer"):
                length = lowered[lowered.index("(") : lowered.index(")") + 1]
                return f"{base}{length}"
            return base
    return lowered


@pytest.fixture(scope="module")
def migrated_engine(tmp_path_factory):
    """A fresh SQLite database taken to head by the real migration chain."""
    db = tmp_path_factory.mktemp("migrations") / "migrated.db"
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db}"
    # A `.env` in the repository root would otherwise win over the override.
    env.pop("DOTENV", None)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, (
        "alembic upgrade head failed on a fresh database:\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    engine = create_engine(f"sqlite:///{db}")
    yield engine
    engine.dispose()


def test_alembic_runs_every_revision_on_a_fresh_database(migrated_engine) -> None:
    """The upgrade itself must succeed, and reach the head revision.

    `0004`–`0007` are written defensively — they inspect the database and add
    only what is missing — because `0001` and `0003` build from live metadata.
    This is the test that would notice if that defensiveness ever stopped being
    enough.

    The expected revision is **read from the chain** rather than written here.
    A hardcoded head turns every new migration into a test edit, which is how a
    stale expectation stops being a guard and becomes a chore — and a hardcoded
    value is itself drift waiting to happen, since the failure it reports is
    "the test is out of date" rather than "the chain is broken".
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    inspector = inspect(migrated_engine)
    assert ALEMBIC_TABLE in inspector.get_table_names()
    with migrated_engine.connect() as connection:
        from sqlalchemy import text

        revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()

    script = ScriptDirectory.from_config(Config(str(REPO_ROOT / "alembic.ini")))
    expected_head = script.get_current_head()
    assert expected_head is not None, "the migration chain declares no head"
    assert revisions == [expected_head], f"expected to be at head {expected_head}, got {revisions}"


def test_the_migrations_create_every_table_the_models_declare(migrated_engine) -> None:
    """A model table with no migration is a table production never gets.

    The `client` fixture calls `create_all`, so every existing test runs against
    a schema that *has* the table. This is the gap that closes.
    """
    migrated = set(inspect(migrated_engine).get_table_names()) - {ALEMBIC_TABLE}
    declared = set(Base.metadata.tables)
    assert declared - migrated == set(), (
        "tables the models declare but no migration creates: "
        f"{sorted(declared - migrated)}"
    )
    assert migrated - declared == set(), (
        "tables a migration creates but no model declares: "
        f"{sorted(migrated - declared)}"
    )


def test_every_column_matches_in_name_type_and_nullability(migrated_engine) -> None:
    inspector = inspect(migrated_engine)
    problems = []
    for table_name in sorted(Base.metadata.tables):
        reflected = {column["name"]: column for column in inspector.get_columns(table_name)}
        for column in Base.metadata.tables[table_name].columns:
            actual = reflected.get(column.name)
            if actual is None:
                problems.append(f"{table_name}.{column.name}: declared but not migrated")
                continue
            actual_type = _normalise(str(actual["type"]))
            declared_type = _normalise(str(column.type))
            if actual_type != declared_type:
                problems.append(
                    f"{table_name}.{column.name}: type {actual_type} in the "
                    f"database, {declared_type} in the model"
                )
            if bool(actual["nullable"]) != bool(column.nullable):
                problems.append(
                    f"{table_name}.{column.name}: nullable={actual['nullable']} in "
                    f"the database, {column.nullable} in the model"
                )
    assert problems == [], "schema drift:\n" + "\n".join(problems)


def test_every_column_in_the_database_is_declared_by_a_model(migrated_engine) -> None:
    """The other direction: a column a migration adds that no model reads.

    A dropped model attribute leaves its column behind forever, because nothing
    generates a `drop_column`. Harmless until someone wonders why the table is
    wider than the code, and a real problem when a later migration wants to
    re-add a column of the same name with a different type.
    """
    inspector = inspect(migrated_engine)
    problems = []
    for table_name in sorted(set(inspector.get_table_names()) - {ALEMBIC_TABLE}):
        declared = {column.name for column in Base.metadata.tables[table_name].columns}
        for column in inspector.get_columns(table_name):
            if column["name"] not in declared:
                problems.append(f"{table_name}.{column['name']}: migrated but not declared")
    assert problems == [], "orphan columns:\n" + "\n".join(problems)


def test_primary_keys_match(migrated_engine) -> None:
    inspector = inspect(migrated_engine)
    problems = []
    for table_name in sorted(Base.metadata.tables):
        actual = inspector.get_pk_constraint(table_name)["constrained_columns"]
        declared = [column.name for column in Base.metadata.tables[table_name].primary_key.columns]
        if sorted(actual) != sorted(declared):
            problems.append(f"{table_name}: database {actual}, model {declared}")
    assert problems == [], "primary key drift:\n" + "\n".join(problems)


def test_foreign_keys_match_including_their_on_delete_action(migrated_engine) -> None:
    """`ondelete` is the whole reason `PRAGMA foreign_keys` matters.

    M1-6 turned SQLite foreign-key enforcement on, which means the `CASCADE` and
    `SET NULL` declared on 17 user-owned columns actually run. A migration that
    created the same column with a different action would silently change what
    deleting a user does, and no other test would notice — the fixtures delete
    through the ORM, which cascades in Python regardless.
    """
    inspector = inspect(migrated_engine)
    problems = []
    for table_name in sorted(Base.metadata.tables):
        actual = {
            (
                tuple(fk["constrained_columns"]),
                tuple(fk["referred_columns"]),
                (fk.get("options") or {}).get("ondelete"),
            )
            for fk in inspector.get_foreign_keys(table_name)
        }
        declared = {
            (
                tuple(element.parent.name for element in constraint.elements),
                tuple(element.column.name for element in constraint.elements),
                constraint.ondelete,
            )
            for constraint in Base.metadata.tables[table_name].foreign_key_constraints
        }
        if actual != declared:
            problems.append(
                f"{table_name}: database {sorted(actual, key=str)}, "
                f"model {sorted(declared, key=str)}"
            )
    assert problems == [], "foreign key drift:\n" + "\n".join(problems)


def test_unique_constraints_and_unique_indexes_match(migrated_engine) -> None:
    """Uniqueness is what A1's registration race depends on.

    A1 made concurrent duplicate-email registration answer 409 by catching
    `IntegrityError` from the unique constraint. If a migration created `users`
    without that constraint, the race would answer 500 again in production while
    every test — which uses `create_all` — still saw 409.
    """
    inspector = inspect(migrated_engine)
    problems = []
    for table_name in sorted(Base.metadata.tables):
        actual = {tuple(item["column_names"]) for item in inspector.get_unique_constraints(table_name)}
        actual |= {
            tuple(index["column_names"])
            for index in inspector.get_indexes(table_name)
            if index.get("unique")
        }
        table = Base.metadata.tables[table_name]
        declared = {
            tuple(column.name for column in constraint.columns)
            for constraint in table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        declared |= {
            tuple(column.name for column in index.columns) for index in table.indexes if index.unique
        }
        if actual != declared:
            problems.append(
                f"{table_name}: database {sorted(actual, key=str)}, "
                f"model {sorted(declared, key=str)}"
            )
    assert problems == [], "uniqueness drift:\n" + "\n".join(problems)


def test_the_two_paths_agree_on_a_real_write(migrated_engine) -> None:
    """A row inserted through the ORM works on a migrated database.

    Reflection compares structure; this compares behaviour. It catches a
    difference reflection cannot see — a missing `server_default`, a column
    whose declared Python default never fires because the migration made it
    nullable, a type that reflects identically but rejects the value.
    """
    from sqlalchemy.orm import sessionmaker

    from backend.app.db.models import Role, User

    factory = sessionmaker(bind=migrated_engine, autoflush=False, autocommit=False)
    with factory() as session:
        role = Role(name="USER")
        session.add(role)
        session.add(User(email="parity@example.com", password_hash="not-a-real-hash"))
        session.commit()

        user = session.query(User).filter_by(email="parity@example.com").one()
        # `created_at` has no Python default: it comes from the server default the
        # migration emitted. If that were missing, this would be None.
        assert user.created_at is not None, "server_default did not fire on the migrated schema"
        assert user.updated_at is not None
