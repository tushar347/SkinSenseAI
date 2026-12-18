"""Add marketplace, seller, community, notification, and reset-token tables."""

from alembic import op
from backend.app.db.base import Base
from backend.app.db import models  # noqa: F401

revision = "0003_marketplace_community"
down_revision = "0002_scan_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    names = {"sellers", "seller_products", "carts", "cart_items", "orders", "order_items", "payments", "community_posts", "community_comments", "community_reports", "notifications", "notification_preferences", "password_reset_tokens"}
    Base.metadata.create_all(bind=op.get_bind(), tables=[table for table in Base.metadata.sorted_tables if table.name in names])


def downgrade() -> None:
    names = {"sellers", "seller_products", "carts", "cart_items", "orders", "order_items", "payments", "community_posts", "community_comments", "community_reports", "notifications", "notification_preferences", "password_reset_tokens"}
    Base.metadata.drop_all(bind=op.get_bind(), tables=[table for table in reversed(Base.metadata.sorted_tables) if table.name in names])