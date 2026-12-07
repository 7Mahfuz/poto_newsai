from datetime import date, datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import get_settings
from app.db import Base

EMB_DIM = get_settings().embedding_dim


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    """Treat naive datetimes as UTC (SQLite returns naive values; Postgres returns aware ones)."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20), default="rss")  # rss | website | sitemap | wordpress | events
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    feed_url: Mapped[str | None] = mapped_column(String(1000))  # discovered feed (or wp-json endpoint) for websites
    category: Mapped[str] = mapped_column(String(60), default="General")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    fetch_interval_min: Mapped[int] = mapped_column(Integer, default=60)
    selectors: Mapped[dict | None] = mapped_column(JSON)  # {"link": "css selector"} for website scraping
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    health: Mapped[str] = mapped_column(String(20), default="unknown")  # ok | warning | error | unknown
    articles_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # The DB deletes a source's articles (ON DELETE CASCADE). passive_deletes stops the ORM from first
    # trying to NULL raw_articles.source_id, which is NOT NULL and made every source delete fail.
    articles: Mapped[list["RawArticle"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )


class StoryCluster(Base):
    __tablename__ = "story_clusters"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(800))
    # collecting | ready | generated | ignored | failed
    status: Mapped[str] = mapped_column(String(20), default="collecting", index=True)
    centroid: Mapped[list[float] | None] = mapped_column(Vector(EMB_DIM))
    embedding_provider: Mapped[str | None] = mapped_column(String(20))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)
    # Automatic draft attempts by the pipeline, and why the last one failed (shown on Stories).
    generation_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)

    articles: Mapped[list["RawArticle"]] = relationship(back_populates="cluster")
    generated: Mapped[list["GeneratedArticle"]] = relationship(back_populates="cluster")


class RawArticle(Base):
    __tablename__ = "raw_articles"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1500), unique=True)
    title: Mapped[str] = mapped_column(String(800))
    author: Mapped[str | None] = mapped_column(String(300))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    feed_summary: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(1500))
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMB_DIM))
    embedding_provider: Mapped[str | None] = mapped_column(String(20))  # gemini | local (never mix)
    facts: Mapped[dict | None] = mapped_column(JSON)
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("story_clusters.id", ondelete="SET NULL"), index=True
    )
    # new | extracted | failed | clustered | duplicate | manual (a submitted transcript; never clustered)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)

    source: Mapped[Source] = relationship(back_populates="articles")
    cluster: Mapped[StoryCluster | None] = relationship(back_populates="articles")


class GeneratedArticle(Base):
    __tablename__ = "generated_articles"
    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("story_clusters.id", ondelete="SET NULL"), index=True
    )
    headline: Mapped[str] = mapped_column(String(500))
    slug: Mapped[str] = mapped_column(String(300), index=True)
    dek: Mapped[str | None] = mapped_column(Text)
    body_md: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    key_points: Mapped[list | None] = mapped_column(JSON)
    fact_map: Mapped[list | None] = mapped_column(JSON)  # [{"claim": str, "source_ids": [raw_article_id]}]
    category: Mapped[str] = mapped_column(String(60), default="General")
    tags: Mapped[list | None] = mapped_column(JSON)
    image_url: Mapped[str | None] = mapped_column(String(1500))
    image_credit: Mapped[str | None] = mapped_column(String(500))
    image_candidates: Mapped[list | None] = mapped_column(JSON)
    # draft | approved | rejected | published
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    originality_score: Mapped[float | None] = mapped_column(Float)  # 1.0 = fully original
    originality_detail: Mapped[dict | None] = mapped_column(JSON)
    fact_check: Mapped[dict | None] = mapped_column(JSON)
    model_used: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None] = mapped_column(Integer)  # +1 / -1 admin feedback
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    cluster: Mapped[StoryCluster | None] = relationship(back_populates="generated")
    sources: Mapped[list[RawArticle]] = relationship(secondary="generated_article_sources")


class GeneratedArticleSource(Base):
    __tablename__ = "generated_article_sources"
    generated_article_id: Mapped[int] = mapped_column(
        ForeignKey("generated_articles.id", ondelete="CASCADE"), primary_key=True
    )
    raw_article_id: Mapped[int] = mapped_column(
        ForeignKey("raw_articles.id", ondelete="CASCADE"), primary_key=True
    )


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(30), default="cron")  # cron | manual | api
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | success | partial | failed
    current_step: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict | None] = mapped_column(JSON)
    errors: Mapped[list | None] = mapped_column(JSON)


class Prompt(Base):
    __tablename__ = "prompts"
    __table_args__ = (UniqueConstraint("key", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), index=True)  # facts | writer | factcheck | image_keywords
    version: Mapped[int] = mapped_column(Integer, default=1)
    system: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class Upload(Base):
    """A photo an editor attached to a transcript draft. Stored in the database (the API host's disk is
    ephemeral) and served publicly at /api/uploads/{id}, so published posts can show it."""

    __tablename__ = "uploads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # random hex: unguessable public URL
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(60))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DraftJob(Base):
    """A story being written in the background from articles an editor picked in a scan.

    The editor keeps working while it runs; the Review queue lists jobs and their progress."""

    __tablename__ = "draft_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(800))  # first picked headline, shown in the list
    # queued | running | done | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    step: Mapped[str | None] = mapped_column(String(20))  # reading | writing (while running)
    request: Mapped[dict] = mapped_column(JSON)  # {"items": [...], "tone": str, "note": str | None}
    article_id: Mapped[int | None] = mapped_column(ForeignKey("generated_articles.id", ondelete="SET NULL"))
    headline: Mapped[str | None] = mapped_column(String(500))
    used: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[list | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Opportunity(Base):
    """A regional funding program, pitch competition or event (Funding / Pitch competitions / Events pages).

    Found from a pasted link, by a search (news, collected articles and, for events, the Potomac24
    organizations' event feeds), or typed in by an editor. Nothing is "live" until an editor approves it."""

    __tablename__ = "opportunities"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # funding | pitch | event
    status: Mapped[str] = mapped_column(String(20), default="review", index=True)  # review | approved | hidden
    title: Mapped[str] = mapped_column(String(300))
    organizer: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[str | None] = mapped_column(Text)
    eligibility: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[str | None] = mapped_column(String(120))  # as written: "Up to $100,000", "$10,000 first prize"; events: cost ("Free")
    deadline: Mapped[date | None] = mapped_column(Date, index=True)
    event_date: Mapped[date | None] = mapped_column(Date, index=True)  # pitch day / demo day / the event's day
    event_time: Mapped[str | None] = mapped_column(String(60))  # as written: "6:00 PM", "9 AM - 1 PM"
    location: Mapped[str | None] = mapped_column(String(200))
    region: Mapped[str | None] = mapped_column(String(40))  # "MD, DC" | "National"
    apply_url: Mapped[str | None] = mapped_column(String(1500))
    source_url: Mapped[str | None] = mapped_column(String(1500), unique=True)  # the page it was found on
    image_url: Mapped[str | None] = mapped_column(String(1500))
    image_credit: Mapped[str | None] = mapped_column(String(300))
    found_via: Mapped[str] = mapped_column(String(20), default="manual")  # link | search | manual
    ai_model: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Recording(Base):
    """A transcript saved from the Record & transcribe page (the text only: audio stays in the browser)."""

    __tablename__ = "recordings"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # recording (made on the page) | upload (an audio file) | typed (pasted or written)
    origin: Mapped[str] = mapped_column(String(20), default="recording")
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)
