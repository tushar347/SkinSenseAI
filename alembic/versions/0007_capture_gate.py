"""Replace the capture gate's measurements with ones that can actually fire.

M3.1 rewrote `ai/inference/quality.py`. The gate's output columns changed with
it, for a measured reason: `blur_score` was the second moment of a `FIND_EDGES`
histogram compared against a threshold of 8.0, and **it could never fire** — a
flat grey 512x512 image scored 127.75 and the minimum across the real dataset
was 71.1. Pillow's `Kernel` filter leaves the outermost pixel ring unfiltered,
so a perfectly flat image came back with a ring of 128 around a field of 0.

The old column is **dropped rather than left in place**. Leaving it would mean
every future reader of the table sees a `blur_score` column, assumes it is the
gate's sharpness signal, and reads a number that means something else. A column
that is present and wrong is worse than a column that is absent, because its
absence is visible and its wrongness is not. Historical rows lose that number,
which is the right outcome: it was never a measurement of sharpness.

Every column is named explicitly and guarded by an inspect-first check, for the
same reason 0004–0006 do it: revisions 0001 and 0003 build their tables from live
`Base.metadata`, so a fresh database already has these columns and a naive
`add_column` fails with "duplicate column name".
"""

from alembic import op
import sqlalchemy as sa


revision = "0007_capture_gate"
down_revision = "0006_verification"
branch_labels = None
depends_on = None


TABLE = "image_quality_results"

_ADDED = (
    ("sharpness", sa.Float()),
    ("clipped_fraction", sa.Float()),
    ("flatness", sa.Float()),
    ("skin_fraction", sa.Float()),
)


def _columns() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    for name, type_ in _ADDED:
        if name not in existing:
            op.add_column(TABLE, sa.Column(name, type_, nullable=True))

    # SQLite implements DROP COLUMN by rebuilding the table, and alembic's batch
    # mode is what makes that safe with the foreign key and unique constraint on
    # `scan_id` intact. Postgres would accept a plain drop_column; the batch form
    # works on both.
    if "blur_score" in _columns():
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column("blur_score")


def downgrade() -> None:
    existing = _columns()
    if "blur_score" not in existing:
        op.add_column(TABLE, sa.Column("blur_score", sa.Float(), nullable=True))
    for name, _type in reversed(_ADDED):
        if name in _columns():
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_column(name)
