"""Daily desk: items found on the Potomac24 list, and potomac24.com categories on articles.

Revision ID: 0010_daily_desk
Revises: 0009_radar_map_social
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_daily_desk"
down_revision: str | None = "0009_radar_map_social"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("generated_articles", sa.Column("p24_categories", sa.JSON(), nullable=True))

    op.create_table(
        "desk_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(length=1500), nullable=False),
        sa.Column("title", sa.String(length=800), nullable=False),
        sa.Column("title_key", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("org_id", sa.String(length=80), nullable=True),
        sa.Column("org_name", sa.String(length=300), nullable=False),
        sa.Column("feed_url", sa.String(length=1500), nullable=True),
        sa.Column("channel", sa.String(length=30), nullable=True),
        sa.Column("section", sa.String(length=20), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("image_url", sa.String(length=1500), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("article_id", sa.Integer(), nullable=True),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["article_id"], ["generated_articles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("url"),
    )
    op.create_index("ix_desk_items_title_key", "desk_items", ["title_key"])
    op.create_index("ix_desk_items_section", "desk_items", ["section"])
    op.create_index("ix_desk_items_status", "desk_items", ["status"])
    op.create_index("ix_desk_items_article_id", "desk_items", ["article_id"])
    op.create_index("ix_desk_items_found_at", "desk_items", ["found_at"])


def downgrade() -> None:
    op.drop_table("desk_items")
    op.drop_column("generated_articles", "p24_categories")
