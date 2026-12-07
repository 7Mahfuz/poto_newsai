"""Events page: the start time of an event ("6:00 PM"), kept as written next to its day.

Revision ID: 0007_event_time
Revises: 0006_opportunities
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_event_time"
down_revision: str | None = "0006_opportunities"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("opportunities", sa.Column("event_time", sa.String(length=60), nullable=True))
    op.create_index("ix_opportunities_event_date", "opportunities", ["event_date"])


def downgrade() -> None:
    op.drop_index("ix_opportunities_event_date", table_name="opportunities")
    op.drop_column("opportunities", "event_time")
