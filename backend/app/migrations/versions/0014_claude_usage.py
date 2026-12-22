"""Claude (paid) usage: one row per call with its tokens, web searches and estimated cost, for the spend shown in
Settings and the monthly limit.

Revision ID: 0014_claude_usage
Revises: 0013_general_news
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_claude_usage"
down_revision: str | None = "0013_general_news"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "claude_usage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("feature", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=60), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("web_searches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("web_fetches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("note", sa.String(length=300), nullable=True),
    )
    op.create_index("ix_claude_usage_at", "claude_usage", ["at"])
    op.create_index("ix_claude_usage_feature", "claude_usage", ["feature"])
    op.create_index("ix_claude_usage_article_id", "claude_usage", ["article_id"])


def downgrade() -> None:
    op.drop_index("ix_claude_usage_article_id", table_name="claude_usage")
    op.drop_index("ix_claude_usage_feature", table_name="claude_usage")
    op.drop_index("ix_claude_usage_at", table_name="claude_usage")
    op.drop_table("claude_usage")
