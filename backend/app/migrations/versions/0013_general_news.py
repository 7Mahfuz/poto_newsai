"""General News: a second stream of regional news (DC, Maryland, Virginia, Pennsylvania websites) beside Potomac24.

Desk items and drafts get a stream ("p24" for everything so far, "general" for the new regional websites) and,
for general news, the state the outlet covers (DC / MD / VA / PA), which the review pages filter by.

Revision ID: 0013_general_news
Revises: 0012_draft_job_ai_wait
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_general_news"
down_revision: str | None = "0012_draft_job_ai_wait"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("desk_items", "generated_articles"):
        op.add_column(table, sa.Column("stream", sa.String(length=20), nullable=False, server_default="p24"))
        op.add_column(table, sa.Column("region", sa.String(length=10), nullable=True))
        op.create_index(f"ix_{table}_stream", table, ["stream"])
        op.create_index(f"ix_{table}_region", table, ["region"])


def downgrade() -> None:
    for table in ("generated_articles", "desk_items"):
        op.drop_index(f"ix_{table}_region", table_name=table)
        op.drop_index(f"ix_{table}_stream", table_name=table)
        with op.batch_alter_table(table) as batch:
            batch.drop_column("region")
            batch.drop_column("stream")
