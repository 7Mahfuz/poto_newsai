"""Maryland MedTech: people and organizations of the Who's Who directory, and their social pages.

Revision ID: 0015_maryland_medtech
Revises: 0014_claude_usage
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_maryland_medtech"
down_revision: str | None = "0014_claude_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # scripts/medtech_copy.py --create-tables may have made them already, before this version was deployed.
    if sa.inspect(op.get_bind()).has_table("medtech_people"):
        return
    op.create_table(
        "medtech_orgs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(length=400), nullable=False, unique=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("website", sa.String(length=1000), nullable=True),
        sa.Column("site_name", sa.String(length=300), nullable=True),
        sa.Column("site_is_other", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.String(length=1500), nullable=True),
        sa.Column("site_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("site_error", sa.Text(), nullable=True),
        sa.Column("added_by", sa.String(length=20), nullable=False, server_default="directory"),
        sa.Column("edited", sa.JSON(), nullable=True),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "medtech_people",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(length=300), nullable=False, unique=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("credentials", sa.String(length=100), nullable=True),
        sa.Column("section", sa.String(length=40), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("known_for", sa.Text(), nullable=True),
        sa.Column("photo_id", sa.String(length=32), nullable=True),
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("medtech_orgs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("listed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("headline", sa.Text(), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("about", sa.Text(), nullable=True),
        sa.Column("followers", sa.Integer(), nullable=True),
        sa.Column("profile", sa.JSON(), nullable=True),
        sa.Column("profile_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("profile_error", sa.Text(), nullable=True),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("added_by", sa.String(length=20), nullable=False, server_default="directory"),
        sa.Column("edited", sa.JSON(), nullable=True),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_medtech_people_section", "medtech_people", ["section"])
    op.create_index("ix_medtech_people_org_id", "medtech_people", ["org_id"])
    op.create_table(
        "medtech_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("person_id", sa.Integer(), sa.ForeignKey("medtech_people.id", ondelete="CASCADE"), nullable=True),
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("medtech_orgs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("found_on", sa.String(length=20), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="ok"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("person_id", "url", name="uq_medtech_link_person"),
        sa.UniqueConstraint("org_id", "url", name="uq_medtech_link_org"),
    )
    for col in ("person_id", "org_id", "platform", "status"):
        op.create_index(f"ix_medtech_links_{col}", "medtech_links", [col])


def downgrade() -> None:
    for col in ("status", "platform", "org_id", "person_id"):
        op.drop_index(f"ix_medtech_links_{col}", table_name="medtech_links")
    op.drop_table("medtech_links")
    op.drop_index("ix_medtech_people_org_id", table_name="medtech_people")
    op.drop_index("ix_medtech_people_section", table_name="medtech_people")
    op.drop_table("medtech_people")
    op.drop_table("medtech_orgs")
