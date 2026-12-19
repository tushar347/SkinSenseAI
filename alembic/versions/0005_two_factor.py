"""Add the two-factor credential table.

Explicit `op.create_table` on purpose, for the same reason 0004 names its
columns: revisions 0001 and 0003 build tables from live `Base.metadata`, so a
model change silently changes what those migrations do. A fresh database created
by 0001 already has this table, so the upgrade checks first and creates only
what is missing.

TODO(M9): rewrite 0001 and 0003 to use explicit `op.create_table` so this
defensive pattern is no longer needed.
"""

from alembic import op
import sqlalchemy as sa


revision = "0005_two_factor"
down_revision = "0004_session_devices"
branch_labels = None
depends_on = None


TABLE = "two_factor_credentials"


def _exists() -> bool:
    return TABLE in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _exists():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        # Fernet ciphertext, never the secret itself.
        sa.Column("secret_ciphertext", sa.String(length=500), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        # SHA-256 hashes of the single-use recovery codes.
        sa.Column("recovery_code_hashes", sa.JSON(), nullable=False),
        # Replay guard for a code that stays valid for its whole 30-second step.
        sa.Column("last_used_step", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_two_factor_credentials_user_id"),
    )


def downgrade() -> None:
    if _exists():
        op.drop_table(TABLE)
