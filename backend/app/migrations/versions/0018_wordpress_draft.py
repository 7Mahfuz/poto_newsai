"""Where a story went on potomac24.com (Send to WordPress).

Revision ID: 0018_wordpress_draft
Revises: 0017_article_views
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_wordpress_draft"
down_revision: str | None = "0017_article_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("generated_articles", sa.Column("wordpress", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("generated_articles", "wordpress")
