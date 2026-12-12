"""Stories that hit an AI rate limit wait and start again by themselves instead of failing.

A draft job can now be "waiting" (status column, no change needed): retry_at says when it may start
again and ai_waits counts how often it has had to wait, so the gaps grow and it gives up after hours.

Revision ID: 0012_draft_job_ai_wait
Revises: 0011_story_type_links
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_draft_job_ai_wait"
down_revision: str | None = "0011_story_type_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("draft_jobs", sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("draft_jobs", sa.Column("ai_waits", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("draft_jobs") as batch:
        batch.drop_column("ai_waits")
        batch.drop_column("retry_at")
