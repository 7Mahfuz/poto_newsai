"""Story generation attempts + last error; indexes for the story window queries.

- story_clusters.generation_attempts / last_error: a failing story is retried at most
  MAX_GENERATION_ATTEMPTS times (was: every hour, forever), and the editor sees why it failed.
- Indexes on story_clusters.first_seen / updated_at: every pipeline run and the Stories page filter
  and sort on them.

Revision ID: 0002_story_attempts
Revises: 0001_baseline
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_story_attempts"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("story_clusters") as batch:  # batch mode: also works on SQLite (tests)
        batch.add_column(sa.Column("generation_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("last_error", sa.Text(), nullable=True))
    op.create_index("ix_story_clusters_first_seen", "story_clusters", ["first_seen"])
    op.create_index("ix_story_clusters_updated_at", "story_clusters", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_story_clusters_updated_at", "story_clusters")
    op.drop_index("ix_story_clusters_first_seen", "story_clusters")
    with op.batch_alter_table("story_clusters") as batch:
        batch.drop_column("last_error")
        batch.drop_column("generation_attempts")
