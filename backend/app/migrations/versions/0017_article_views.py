"""Who opened which story (the Checked tab of the review pages).

Revision ID: 0017_article_views
Revises: 0016_users
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_article_views"
down_revision: str | None = "0016_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "article_views",
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("generated_articles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    if op.get_bind().dialect.name == "postgresql":  # as for "users": not readable with Supabase's public key
        op.execute("ALTER TABLE article_views ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("article_views")
