"""The pictures inside each source page (its main picture is image_url).

Revision ID: 0019_source_pictures
Revises: 0018_wordpress_draft
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_source_pictures"
down_revision: str | None = "0018_wordpress_draft"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("raw_articles", sa.Column("images", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("raw_articles", "images")
