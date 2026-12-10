"""Draft type badges (news / event / funding / pitch) and the links found in each source page.

Existing drafts get a type: from the Daily desk item they were written from, from the Funding / Pitch /
Events cards behind them, else guessed from the headline and summary.

Revision ID: 0011_story_type_links
Revises: 0010_daily_desk
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_story_type_links"
down_revision: str | None = "0010_daily_desk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("raw_articles", sa.Column("links", sa.JSON(), nullable=True))
    op.add_column(
        "generated_articles", sa.Column("story_type", sa.String(length=20), nullable=False, server_default="news")
    )
    op.create_index("ix_generated_articles_story_type", "generated_articles", ["story_type"])
    _backfill()


def _backfill() -> None:
    from app.services import story_type
    from app.services.opportunity_story import opportunity_id_from_url

    conn = op.get_bind()
    arts = conn.execute(sa.text("SELECT id, headline, summary, p24_categories FROM generated_articles")).all()
    if not arts:
        return
    desk = {
        aid: (section, title)
        for aid, section, title in conn.execute(
            sa.text("SELECT article_id, section, title FROM desk_items WHERE article_id IS NOT NULL")
        )
    }
    card_kind = dict(conn.execute(sa.text("SELECT id, kind FROM opportunities")).all())
    kinds_by_article: dict[int, set[str]] = {}
    for aid, url in conn.execute(
        sa.text(
            "SELECT s.generated_article_id, r.url FROM generated_article_sources s "
            "JOIN raw_articles r ON r.id = s.raw_article_id WHERE r.url LIKE 'internal://opportunities/%'"
        )
    ):
        oid = opportunity_id_from_url(url)
        if oid in card_kind:
            kinds_by_article.setdefault(aid, set()).add(card_kind[oid])
    for aid, headline, summary, cats in arts:
        if isinstance(cats, str):  # JSON read back as text on some drivers
            import json

            try:
                cats = json.loads(cats)
            except ValueError:
                cats = None
        cats = cats if isinstance(cats, list) else None
        if aid in kinds_by_article:
            kind = story_type.from_cards(kinds_by_article[aid])
        elif aid in desk:
            section, title = desk[aid]
            kind = story_type.from_section(section, title, headline, categories=cats)
        else:
            kind = story_type.guess(headline, summary, cats)
        if kind != "news":
            conn.execute(sa.text("UPDATE generated_articles SET story_type = :k WHERE id = :i"), {"k": kind, "i": aid})


def downgrade() -> None:
    op.drop_index("ix_generated_articles_story_type", table_name="generated_articles")
    op.drop_column("generated_articles", "story_type")
    op.drop_column("raw_articles", "links")
