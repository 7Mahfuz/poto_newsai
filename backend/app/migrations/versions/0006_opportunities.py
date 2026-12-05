"""Funding programs and pitch competitions (Funding / Pitch competitions pages).

Revision ID: 0006_opportunities
Revises: 0005_recordings
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_opportunities"
down_revision: str | None = "0005_recordings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "opportunities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("organizer", sa.String(length=200), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("eligibility", sa.Text(), nullable=True),
        sa.Column("amount", sa.String(length=120), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("event_date", sa.Date(), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("region", sa.String(length=40), nullable=True),
        sa.Column("apply_url", sa.String(length=1500), nullable=True),
        sa.Column("source_url", sa.String(length=1500), nullable=True),
        sa.Column("image_url", sa.String(length=1500), nullable=True),
        sa.Column("image_credit", sa.String(length=300), nullable=True),
        sa.Column("found_via", sa.String(length=20), nullable=False),
        sa.Column("ai_model", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_url"),
    )
    op.create_index("ix_opportunities_kind", "opportunities", ["kind"])
    op.create_index("ix_opportunities_status", "opportunities", ["status"])
    op.create_index("ix_opportunities_deadline", "opportunities", ["deadline"])
    op.create_index("ix_opportunities_created_at", "opportunities", ["created_at"])


def downgrade() -> None:
    for ix in ("created_at", "deadline", "status", "kind"):
        op.drop_index(f"ix_opportunities_{ix}", table_name="opportunities")
    op.drop_table("opportunities")
