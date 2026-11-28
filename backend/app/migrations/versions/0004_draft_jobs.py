"""Background story-writing jobs (stories written from articles picked in a scan).

Revision ID: 0004_draft_jobs
Revises: 0003_uploads
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_draft_jobs"
down_revision: str | None = "0003_uploads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "draft_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=800), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("step", sa.String(length=20), nullable=True),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("generated_articles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("headline", sa.String(length=500), nullable=True),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("dismissed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_draft_jobs_status", "draft_jobs", ["status"])
    op.create_index("ix_draft_jobs_created_at", "draft_jobs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_draft_jobs_created_at", table_name="draft_jobs")
    op.drop_index("ix_draft_jobs_status", table_name="draft_jobs")
    op.drop_table("draft_jobs")
