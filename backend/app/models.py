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
    # Apply / register links and the links in the article: [{"url", "text", "kind"}] (services/links.py)
    links: Mapped[list | None] = mapped_column(JSON)
    # The other photos in the page or post: [{"url", "alt"}]; None = never read (services/source_photos.py)
    images: Mapped[list | None] = mapped_column(JSON)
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
    # Social pack (LinkedIn post, X thread, newsletter blurb, Instagram cards) written from this article.
    social_pack: Mapped[dict | None] = mapped_column(JSON)
    # Sections of potomac24.com the story belongs in (category names from the site, e.g. ["Maryland News",
    # "Funding"]); the first is the main one. Set by the daily desk's AI, changed by the editor on Review.
    p24_categories: Mapped[list | None] = mapped_column(JSON)
    # What the story is about: news | event | funding | pitch (badge on the Review queue; services/story_type.py)
    story_type: Mapped[str] = mapped_column(String(20), default="news", index=True)
    # p24 (Potomac24 News Review) | general (General News Review: regional news websites)
    stream: Mapped[str] = mapped_column(String(20), default="p24", server_default="p24", index=True)
    region: Mapped[str | None] = mapped_column(String(10), index=True)  # general news: DC | MD | VA | PA
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Sent to potomac24.com as a draft: {"post_id", "edit_url", "sent_at"} (services/wordpress_send.py)
    wordpress: Mapped[dict | None] = mapped_column(JSON)

    cluster: Mapped[StoryCluster | None] = relationship(back_populates="generated")
    sources: Mapped[list[RawArticle]] = relationship(secondary="generated_article_sources")

    @property
    def body_text(self) -> str:
        """The story's text without the pictures placed in it: what the AI and the checks read."""
        from app.services.body_images import strip

        return strip(self.body_md)

    @property
    def word_count(self) -> int:
        """Words in the story's body (not counting the "How to get involved" link box): read by the schemas."""
        from app.services.draft_info import word_count

        return word_count(self.body_md)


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


class ClaudeUsage(Base):
    """One paid Claude call (services/claude.py): its tokens, web searches and estimated cost (list prices), for the
    spend shown in Settings and the monthly limit. The Claude Console has the official figures."""

    __tablename__ = "claude_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    feature: Mapped[str] = mapped_column(String(40), index=True)  # research | read_pictures | picture_prompt | ...
    model: Mapped[str] = mapped_column(String(60))
    article_id: Mapped[int | None] = mapped_column(Integer, index=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    web_searches: Mapped[int] = mapped_column(Integer, default=0)
    web_fetches: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)  # US dollars, estimated
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str | None] = mapped_column(String(300))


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
    # queued | running | waiting (the AI was rate-limited; starts again by itself) | done | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    step: Mapped[str | None] = mapped_column(String(20))  # reading | writing (while running)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # waiting: not before this
    ai_waits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # times it had to wait for the AI
    request: Mapped[dict] = mapped_column(JSON)  # {"items": [...], "tone": str, "note": str | None}
    article_id: Mapped[int | None] = mapped_column(ForeignKey("generated_articles.id", ondelete="SET NULL"))
    # Set when the story is written from an editorial workspace, so the workspace can list its drafts.
    workspace_id: Mapped[int | None] = mapped_column(ForeignKey("workspaces.id", ondelete="SET NULL"), index=True)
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


class Workspace(Base):
    """An editorial workspace: one conversation with the AI about one event, interview or project, with
    everything attached to it (documents, pictures, transcripts) and the drafts written from it."""

    __tablename__ = "workspaces"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    # Event details, used by the AI and as facts for the article.
    event_title: Mapped[str | None] = mapped_column(String(300))
    organization: Mapped[str | None] = mapped_column(String(300))
    event_date: Mapped[date | None] = mapped_column(Date)
    location: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)  # the editor's brief: angle, audience, what matters
    # Confirmed speakers: [{"label": "Speaker 1", "name": "Jane Doe", "role": "CEO, TEDCO"}]
    speakers: Mapped[list | None] = mapped_column(JSON)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)


class WorkspaceItem(Base):
    """Something attached to a workspace. Only the text is kept (plus pictures, which articles can use):
    original documents, audio and video stay with the editor, so the free database doesn't fill up."""

    __tablename__ = "workspace_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    # document | image | transcript | note
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    filename: Mapped[str | None] = mapped_column(String(300))
    mime_type: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    # ready | transcribing (a long recording whose parts are still coming in) | failed
    status: Mapped[str] = mapped_column(String(20), default="ready")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # switched off = the AI doesn't read it
    upload_id: Mapped[str | None] = mapped_column(ForeignKey("uploads.id", ondelete="SET NULL"))
    recording_id: Mapped[int | None] = mapped_column(ForeignKey("recordings.id", ondelete="SET NULL"))
    # Extra facts: pages, parts_total, parts_done, duration_seconds, warning, transcribed_with ...
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkspaceMessage(Base):
    """One turn of the workspace chat."""

    __tablename__ = "workspace_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    # chat | quotes | speakers | revision | article | note
    kind: Mapped[str] = mapped_column(String(20), default="chat")
    content: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(200))
    article_id: Mapped[int | None] = mapped_column(ForeignKey("generated_articles.id", ondelete="SET NULL"))
    # quotes: [...]; revision: {"before": ..., "after": ...}; chat: {"trimmed": [...]} ...
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class IngestToken(Base):
    """A key a recorder, phone app or automation uses to send recordings to the inbox. Only its hash is kept."""

    __tablename__ = "ingest_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(16))  # first characters, so the editor can tell keys apart
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboxRecording(Base):
    """A recording that arrived by itself (ingest API, Google Drive folder or email) and is transcribed
    in the background, waiting for an editor to move it into a workspace."""

    __tablename__ = "inbox_recordings"
    __table_args__ = (UniqueConstraint("source", "source_ref", name="uq_inbox_source_ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(20))  # api | drive | email
    source_ref: Mapped[str | None] = mapped_column(String(500))  # Drive file id / Message-ID / URL: never imported twice
    sender: Mapped[str | None] = mapped_column(String(200))  # the key's name, or the email sender
    filename: Mapped[str | None] = mapped_column(String(300))
    mime_type: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int | None] = mapped_column(Integer)
    # The audio, kept only until it is transcribed (Drive and URL recordings are downloaded again instead).
    data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    audio_url: Mapped[str | None] = mapped_column(Text)
    # queued | transcribing | done | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    step: Mapped[str | None] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text, default="")
    # Long recordings are transcribed in parts; a retry after a limit or restart carries on after parts_done.
    parts_done: Mapped[int] = mapped_column(Integer, default=0)
    parts_total: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    transcribed_with: Mapped[str | None] = mapped_column(String(200))
    workspace_id: Mapped[int | None] = mapped_column(ForeignKey("workspaces.id", ondelete="SET NULL"))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("workspace_items.id", ondelete="SET NULL"))
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeskItem(Base):
    """Daily desk: one item the hourly run found on the Potomac24 list (an organization's news, an event, a
    funding announcement). Fresh items get a draft written automatically; the rest wait for an editor."""

    __tablename__ = "desk_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1500), unique=True)
    title: Mapped[str] = mapped_column(String(800))
    title_key: Mapped[str] = mapped_column(String(200), index=True)  # normalized title: catches repeats
    summary: Mapped[str | None] = mapped_column(Text)
    org_id: Mapped[str | None] = mapped_column(String(80))
    org_name: Mapped[str] = mapped_column(String(300))
    feed_url: Mapped[str | None] = mapped_column(String(1500))
    channel: Mapped[str | None] = mapped_column(String(30))  # news | mentions | events | youtube ...
    section: Mapped[str] = mapped_column(String(20), index=True)  # news | events | funding
    # p24 (the Potomac24 list) | general (regional news websites, services/general_news.py)
    stream: Mapped[str] = mapped_column(String(20), default="p24", server_default="p24", index=True)
    region: Mapped[str | None] = mapped_column(String(10), index=True)  # general news: DC | MD | VA | PA
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    image_url: Mapped[str | None] = mapped_column(String(1500))
    extra: Mapped[dict | None] = mapped_column(JSON)  # event location, organizer, description
    # queued (written next run) | writing | drafted | older (not auto-written) | skipped | failed | dismissed | duplicate
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    article_id: Mapped[int | None] = mapped_column(ForeignKey("generated_articles.id", ondelete="SET NULL"), index=True)
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Signal(Base):
    """Scoop Radar: a public record that can be an early story. An SEC Form D (a company in the region
    raising money) or a federal SBIR/STTR award. Nothing is written until an editor asks for a draft."""

    __tablename__ = "signals"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # form_d | award
    source_ref: Mapped[str] = mapped_column(String(200), unique=True)  # SEC accession number / award id
    company: Mapped[str] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(10), index=True)
    amount: Mapped[float | None] = mapped_column(Float)  # US dollars: amount raised so far / award amount
    amount_text: Mapped[str | None] = mapped_column(String(120))
    filed_on: Mapped[date | None] = mapped_column(Date, index=True)
    title: Mapped[str] = mapped_column(String(500))  # one line: "Treseder AI raised $1.2M (SAFEs)"
    url: Mapped[str] = mapped_column(String(1500))  # the filing or award on sec.gov / usaspending.gov
    is_fund: Mapped[bool] = mapped_column(Boolean, default=False)  # a pooled investment fund, not a company
    is_amendment: Mapped[bool] = mapped_column(Boolean, default=False)
    # Everything else from the record: people, industry, securities, agency, award description ...
    details: Mapped[dict | None] = mapped_column(JSON)
    # What NewsAI already knows about the company: [{"kind": "org" | "story", "name": str, "id": ..., "url": ...}]
    matched: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)  # new | drafted | dismissed
    article_id: Mapped[int | None] = mapped_column(ForeignKey("generated_articles.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Entity(Base):
    """Ecosystem Map: a company, person, investor, university, agency, program or organization in the region."""

    __tablename__ = "entities"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    key: Mapped[str] = mapped_column(String(300), unique=True)  # the name, lower case, no punctuation or "Inc."
    # company | person | investor | university | government | program | organization | event
    kind: Mapped[str] = mapped_column(String(30), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    mentions: Mapped[int] = mapped_column(Integer, default=0)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # an editor removed it from the map
    meta: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class EntityAlias(Base):
    """Another name for an entity (kept when an editor merges two), so the map never splits it again."""

    __tablename__ = "entity_aliases"
    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)


class EntityLink(Base):
    """A relationship between two entities, with the record it came from."""

    __tablename__ = "entity_links"
    __table_args__ = (UniqueConstraint("a_id", "b_id", "relation", "source_type", "source_id", name="uq_entity_link"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    b_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    # funded | founded | leads | works_at | partners | runs | spoke_at | awarded | acquired | related
    relation: Mapped[str] = mapped_column(String(30))
    evidence: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(20))  # article | signal | opportunity | workspace
    source_id: Mapped[int] = mapped_column(Integer)
    happened_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EntityMention(Base):
    """Where an entity appears: a story, a filing, a listing or an event workspace (the entity's timeline)."""

    __tablename__ = "entity_mentions"
    __table_args__ = (UniqueConstraint("entity_id", "source_type", "source_id", name="uq_entity_mention"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(1500))
    role: Mapped[str | None] = mapped_column(Text)  # what it did in that record
    happened_on: Mapped[date | None] = mapped_column(Date, index=True)


class GraphSource(Base):
    """A record the Ecosystem Map has already read, so it is read once."""

    __tablename__ = "graph_sources"
    source_type: Mapped[str] = mapped_column(String(20), primary_key=True)
    source_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="done")  # done | failed
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MedtechOrg(Base):
    """Maryland MedTech: an organization of the Who's Who directory, with what its own website says about it."""

    __tablename__ = "medtech_orgs"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(400), unique=True)  # name + website: two NIH offices stay two rows
    name: Mapped[str] = mapped_column(String(300))
    website: Mapped[str | None] = mapped_column(String(1000))
    site_name: Mapped[str | None] = mapped_column(String(300))  # what the website calls itself
    # The website names another organization (the company was bought, or it is a parent's site): so may its social pages.
    site_is_other: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(String(1500))
    site_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    site_error: Mapped[str | None] = mapped_column(Text)
    added_by: Mapped[str] = mapped_column(String(20), default="directory")  # directory | editor
    edited: Mapped[list | None] = mapped_column(JSON)  # fields an editor set: an update leaves them alone
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # removed by an editor: an update doesn't bring it back
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class MedtechPerson(Base):
    """Maryland MedTech: a person of the Who's Who directory, with their public LinkedIn profile (no contact details)."""

    __tablename__ = "medtech_people"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(300), unique=True)  # the name, lower case, without PhD / MD
    name: Mapped[str] = mapped_column(String(300))
    credentials: Mapped[str | None] = mapped_column(String(100))  # "MD, MPH"
    section: Mapped[str] = mapped_column(String(40), index=True)  # the directory's section: exits, capital, founders ...
    position: Mapped[int] = mapped_column(Integer, default=0)  # the directory's order
    role: Mapped[str | None] = mapped_column(Text)
    known_for: Mapped[str | None] = mapped_column(Text)
    photo_id: Mapped[str | None] = mapped_column(String(32))  # uploads.id
    org_id: Mapped[int | None] = mapped_column(ForeignKey("medtech_orgs.id", ondelete="SET NULL"), index=True)
    listed: Mapped[bool] = mapped_column(Boolean, default=True)  # False: no longer in the directory
    # From LinkedIn
    headline: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    about: Mapped[str | None] = mapped_column(Text)
    followers: Mapped[int | None] = mapped_column(Integer)
    # {"current": [...], "experience": [...], "education": [...], "skills": [...], "honors": [...], ...}
    profile: Mapped[dict | None] = mapped_column(JSON)
    profile_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_error: Mapped[str | None] = mapped_column(Text)
    searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # web search for other accounts
    added_by: Mapped[str] = mapped_column(String(20), default="directory")  # directory | editor
    edited: Mapped[list | None] = mapped_column(JSON)  # fields an editor set: an update leaves them alone
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # removed by an editor: an update doesn't bring it back
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class MedtechLink(Base):
    """Maryland MedTech: a social page, news page or feed of one person or one organization, and where it was found."""

    __tablename__ = "medtech_links"
    __table_args__ = (
        UniqueConstraint("person_id", "url", name="uq_medtech_link_person"),
        UniqueConstraint("org_id", "url", name="uq_medtech_link_org"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("medtech_people.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("medtech_orgs.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(20), index=True)  # linkedin | x | facebook ... | bio | news | feed
    url: Mapped[str] = mapped_column(String(1000))
    found_on: Mapped[str] = mapped_column(String(20))  # directory | website | linkedin | search | editor
    evidence: Mapped[str | None] = mapped_column(Text)  # the page or search result it came from
    # ok | check (found by name: an editor confirms it is the right one) | removed (kept so it isn't added again)
    status: Mapped[str] = mapped_column(String(10), default="ok", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    """Someone who can sign in. The master admin of the server settings (ADMIN_EMAIL) is not stored here."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # always lower case
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(10), default="user")  # master | admin | user
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # goes up to sign every device out
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArticleView(Base):
    """Someone opened a story on its review page (services/article_views.py)."""

    __tablename__ = "article_views"
    article_id: Mapped[int] = mapped_column(ForeignKey("generated_articles.id", ondelete="CASCADE"), primary_key=True)
    # users.id; 0 is the account in the server settings. Not a foreign key: a deleted account's visits stay.
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120))  # for accounts deleted since
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    checked: Mapped[bool] = mapped_column(Boolean, default=True)  # False: moved back to In review since
