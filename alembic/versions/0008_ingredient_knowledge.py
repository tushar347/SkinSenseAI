"""Give the ingredient tables the fields a knowledge base needs: what a fact is, where it came from, how much it may be trusted.

M3.6 asks for "an ingredient knowledge base with source and confidence fields".
Before this revision `ingredients` had a name and free-text `usage_notes`, which
cannot answer the question the suitability engine (M3.7) has to ask — *how sure
are we, and who said so?* A free-text note reads as authoritative whatever it
contains, so an unreviewed sentence and a reviewed fact were indistinguishable in
the same column.

## Why the closed vocabularies include `UNKNOWN`

`irritancy`, `comedogenicity`, `pregnancy_flag`, `sensitivity_flag` and
`confidence` are `String` columns holding a closed set whose members include
`UNKNOWN`. They are not nullable booleans, because "we have not reviewed this
ingredient" and "we reviewed it and found nothing to flag" are different claims
and a boolean cannot hold both. The default is `UNKNOWN` for every one of them,
so an ingredient inserted without review is honestly unreviewed rather than
silently safe — the default that would make the suitability engine dangerous.

## Why `source` is nullable and `confidence` is not

A row with no source must be storable: an ingredient read from a label is real
information even when nobody has reviewed it, and refusing to store it would
push the parser toward inventing a source. The honest representation is a null
source plus `confidence = UNKNOWN`, and the suitability engine treats that pair
as "no evidence", never as "no risk".

## Why every column is named explicitly with an inspect-first guard

Revisions `0001` and `0003` build their tables from live `Base.metadata`, so on a
fresh database these columns already exist and a naive `add_column` fails with
"duplicate column name". This is the same defensive pattern as 0004–0007.
"""

from alembic import op
import sqlalchemy as sa


revision = "0008_ingredient_knowledge"
down_revision = "0007_capture_gate"
branch_labels = None
depends_on = None


_INGREDIENT_COLUMNS = (
    ("function", sa.String(length=80), True),
    ("irritancy", sa.String(length=20), False),
    ("comedogenicity", sa.String(length=20), False),
    ("pregnancy_flag", sa.String(length=20), False),
    ("sensitivity_flag", sa.String(length=20), False),
    ("source", sa.String(length=200), True),
    ("confidence", sa.String(length=20), False),
    ("reviewed_at", sa.DateTime(timezone=True), True),
    ("reviewed_by", sa.String(length=36), True),
)

_ALIAS_COLUMNS = (
    ("source", sa.String(length=200), True),
    ("confidence", sa.String(length=20), False),
)

_RULE_COLUMNS = (
    ("source", sa.String(length=200), True),
    ("confidence", sa.String(length=20), False),
)

# Columns whose default is the honest "not reviewed" value rather than NULL.
_UNKNOWN_DEFAULTED = ("irritancy", "comedogenicity", "pregnancy_flag", "sensitivity_flag", "confidence")


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def _add_missing(table: str, columns: tuple) -> None:
    existing = _columns(table)
    for name, type_, nullable in columns:
        if name in existing:
            continue
        if name in _UNKNOWN_DEFAULTED:
            # Existing rows get `UNKNOWN`, not NULL: a null flag would read as
            # "no flag", which is the absence of evidence presented as evidence
            # of absence.
            op.add_column(
                table,
                sa.Column(name, type_, nullable=False, server_default="UNKNOWN"),
            )
            continue
        if name == "reviewed_by":
            op.add_column(
                table,
                sa.Column(
                    name,
                    type_,
                    sa.ForeignKey("users.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            )
            continue
        op.add_column(table, sa.Column(name, type_, nullable=nullable))


def upgrade() -> None:
    _add_missing("ingredients", _INGREDIENT_COLUMNS)
    _add_missing("ingredient_aliases", _ALIAS_COLUMNS)
    _add_missing("ingredient_rules", _RULE_COLUMNS)


def downgrade() -> None:
    for table, columns in (
        ("ingredient_rules", _RULE_COLUMNS),
        ("ingredient_aliases", _ALIAS_COLUMNS),
        ("ingredients", _INGREDIENT_COLUMNS),
    ):
        existing = _columns(table)
        for name, _type, _nullable in reversed(columns):
            if name not in existing:
                continue
            if name == "reviewed_by":
                with op.batch_alter_table(table) as batch:
                    batch.drop_column(name)
                continue
            with op.batch_alter_table(table) as batch:
                batch.drop_column(name)
