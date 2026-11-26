"""Baseline: the schema as it was created by Base.metadata.create_all() before migrations existed.

Databases created that way are adopted automatically: app.db.run_migrations() stamps them at this
revision (nothing is re-created) and then applies the newer migrations.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

from app.models import EMB_DIM

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False, unique=True),
        sa.Column("feed_url", sa.String(1000), nullable=True),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("fetch_interval_min", sa.Integer(), nullable=False),
        sa.Column("selectors", sa.JSON(), nullable=True),
        sa.Column("etag", sa.String(300), nullable=True),
        sa.Column("last_modified", sa.String(100), nullable=True),
        sa.Column("last_fetched_at", TZ, nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("health", sa.String(20), nullable=False),
        sa.Column("articles_count", sa.Integer(), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
    )

    op.create_table(
        "story_clusters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(800), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("centroid", Vector(EMB_DIM), nullable=True),
        sa.Column("embedding_provider", sa.String(20), nullable=True),
        sa.Column("first_seen", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
    )
    op.create_index("ix_story_clusters_status", "story_clusters", ["status"])

    op.create_table(
        "raw_articles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("url", sa.String(1500), nullable=False, unique=True),
        sa.Column("title", sa.String(800), nullable=False),
        sa.Column("author", sa.String(300), nullable=True),
        sa.Column("published_at", TZ, nullable=True),
        sa.Column("fetched_at", TZ, nullable=False),
        sa.Column("feed_summary", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(1500), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("embedding", Vector(EMB_DIM), nullable=True),
        sa.Column("embedding_provider", sa.String(20), nullable=True),
        sa.Column("facts", sa.JSON(), nullable=True),
        sa.Column("cluster_id", sa.Integer(), sa.ForeignKey("story_clusters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
    )
    for col in ("source_id", "fetched_at", "content_hash", "cluster_id", "status"):
        op.create_index(f"ix_raw_articles_{col}", "raw_articles", [col])

    op.create_table(
        "generated_articles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cluster_id", sa.Integer(), sa.ForeignKey("story_clusters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("headline", sa.String(500), nullable=False),
        sa.Column("slug", sa.String(300), nullable=False),
        sa.Column("dek", sa.Text(), nullable=True),
        sa.Column("body_md", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("key_points", sa.JSON(), nullable=True),
        sa.Column("fact_map", sa.JSON(), nullable=True),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("image_url", sa.String(1500), nullable=True),
        sa.Column("image_credit", sa.String(500), nullable=True),
        sa.Column("image_candidates", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("originality_score", sa.Float(), nullable=True),
        sa.Column("originality_detail", sa.JSON(), nullable=True),
        sa.Column("fact_check", sa.JSON(), nullable=True),
        sa.Column("model_used", sa.String(120), nullable=True),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.Column("reviewed_at", TZ, nullable=True),
    )
    for col in ("cluster_id", "slug", "status", "created_at"):
        op.create_index(f"ix_generated_articles_{col}", "generated_articles", [col])

    op.create_table(
        "generated_article_sources",
        sa.Column(
            "generated_article_id",
            sa.Integer(),
            sa.ForeignKey("generated_articles.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("raw_article_id", sa.Integer(), sa.ForeignKey("raw_articles.id", ondelete="CASCADE"), primary_key=True),
    )

    op.create_table(
        "pipeline_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trigger", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("current_step", sa.String(40), nullable=True),
        sa.Column("started_at", TZ, nullable=False),
        sa.Column("finished_at", TZ, nullable=True),
        sa.Column("stats", sa.JSON(), nullable=True),
        sa.Column("errors", sa.JSON(), nullable=True),
    )
    op.create_index("ix_pipeline_runs_started_at", "pipeline_runs", ["started_at"])

    op.create_table(
        "prompts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.UniqueConstraint("key", "version"),
    )
    op.create_index("ix_prompts_key", "prompts", ["key"])

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    for table in (
        "app_settings",
        "prompts",
        "pipeline_runs",
        "generated_article_sources",
        "generated_articles",
        "raw_articles",
        "story_clusters",
        "sources",
    ):
        op.drop_table(table)
