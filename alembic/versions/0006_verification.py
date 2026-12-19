"""Add contact verification: phone number, verified-at columns and codes.

Explicit `op.add_column` and `op.create_table`, with an inspect-first guard, for
the same reason 0004 and 0005 do it: revisions 0001 and 0003 build tables from
live `Base.metadata`, so a fresh database already has these columns and a
naive `add_column` fails with "duplicate column name".

TODO(M9): rewrite 0001 and 0003 to use explicit `op.create_table` so this
defensive pattern is no longer needed.
"""

from alembic import op
import sqlalchemy as sa


revision = "0006_verification"
down_revision = "0005_two_factor"
branch_labels = None
depends_on = None


TABLE = "verification_codes"

_USER_COLUMNS = (
    ("phone", sa.String(length=20)),
    ("email_verified_at", sa.DateTime(timezone=True)),
    ("phone_verified_at", sa.DateTime(timezone=True)),
)


def _user_columns() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if "users" not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns("users")}


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    existing = _user_columns()
    for name, type_ in _USER_COLUMNS:
        if name not in existing:
            op.add_column("users", sa.Column(name, type_, nullable=True))

    # A unique index rather than a constraint, because SQLite and PostgreSQL both
    # allow repeated NULLs in one: many accounts have no phone, but one number
    # must not belong to two accounts.
    if "phone" not in existing:
        op.create_index("ix_users_phone", "users", ["phone"], unique=True)

    if TABLE in _tables():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(length=10), nullable=False),
        sa.Column("destination", sa.String(length=320), nullable=False),
        # SHA-256 of the code, never the code itself.
        sa.Column("code_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "channel", "destination", name="uq_verification_user_channel_destination"),
    )


def downgrade() -> None:
    if TABLE in _tables():
        op.drop_table(TABLE)
    existing = _user_columns()
    if "phone" in existing:
        op.drop_index("ix_users_phone", table_name="users")
    for name, _type in reversed(_USER_COLUMNS):
        if name in existing:
            op.drop_column("users", name)
