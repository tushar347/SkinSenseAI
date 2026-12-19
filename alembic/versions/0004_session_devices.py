"""Add device metadata to user sessions.

Explicit `op.add_column` on purpose: revisions 0001 and 0003 build tables from
live `Base.metadata` (`create_all`) instead of naming their columns, so any model
change silently changes what those migrations do. That is not hypothetical — the
first run of this revision failed with "duplicate column name: user_agent",
because a fresh database had already been given these columns by 0001.

So this revision asks the database which columns exist and adds only the missing
ones. That is correct on both paths: a database created from the current models
(already has them) and a database created before this change (does not).

TODO(M9): rewrite 0001 and 0003 to use explicit `op.create_table` so this
defensive pattern is no longer needed.
"""

from alembic import op
import sqlalchemy as sa


revision = "0004_session_devices"
down_revision = "0003_marketplace_community"
branch_labels = None
depends_on = None


_COLUMNS = (
    ("user_agent", sa.String(length=300)),
    ("ip_address", sa.String(length=64)),
    ("last_used_at", sa.DateTime(timezone=True)),
)


def _existing() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if "user_sessions" not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns("user_sessions")}


def upgrade() -> None:
    existing = _existing()
    for name, type_ in _COLUMNS:
        if name not in existing:
            op.add_column("user_sessions", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    existing = _existing()
    for name, _type in reversed(_COLUMNS):
        if name in existing:
            op.drop_column("user_sessions", name)
