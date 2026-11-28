from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    token: str
    email: str


# ---- Sources -------------------------------------------------------------
SourceType = Literal["rss", "website", "sitemap", "wordpress", "events"]


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: SourceType = "rss"
    url: HttpUrl
    category: str = "General"
    active: bool = True
    fetch_interval_min: int = Field(60, ge=10, le=24 * 60)
    selectors: dict | None = None


class SourcePatch(BaseModel):
    name: str | None = None
    type: SourceType | None = None
    url: HttpUrl | None = None
    category: str | None = None
    active: bool | None = None
    fetch_interval_min: int | None = Field(None, ge=10, le=24 * 60)
    selectors: dict | None = None


class SourceOut(ORM):
    id: int
    name: str
    type: str
    url: str
    feed_url: str | None
    category: str
    active: bool
    fetch_interval_min: int
    selectors: dict | None
    last_fetched_at: datetime | None
    last_error: str | None
    health: str
    articles_count: int
    created_at: datetime


class SourceTestIn(BaseModel):
    type: SourceType = "rss"
    url: HttpUrl
    selectors: dict | None = None


class PreviewItem(BaseModel):
    url: str
    title: str
    summary: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None


class SourceTestOut(BaseModel):
    ok: bool
    method: str | None = None
    feed_url: str | None = None
    feed_title: str | None = None
    items: list[PreviewItem] = []
    error: str | None = None


# ---- Articles ------------------------------------------------------------
class SourceRef(ORM):
    id: int
    name: str
    category: str


class RawArticleOut(ORM):
    id: int
    url: str
    title: str
    author: str | None
    published_at: datetime | None
    fetched_at: datetime
    image_url: str | None
    status: str
    source: SourceRef
    # False until the full text has been extracted; such articles can't be used to build a draft yet.
    has_text: bool = False


class RawArticleDetail(RawArticleOut):
    text: str | None
    feed_summary: str | None
    facts: dict | None


class ArticleCard(ORM):
    id: int
    headline: str
    dek: str | None
    summary: str | None
    category: str
    tags: list | None
    image_url: str | None
    status: str
    originality_score: float | None
    fact_verdict: str | None = None
    source_names: list[str] = []
    source_count: int = 0
    created_at: datetime


class ArticleDetail(ORM):
    id: int
    cluster_id: int | None
    headline: str
    slug: str
    dek: str | None
    body_md: str
    summary: str | None
    key_points: list | None
    fact_map: list | None
    category: str
    tags: list | None
    image_url: str | None
    image_credit: str | None
    image_candidates: list | None
    status: str
    originality_score: float | None
    originality_detail: dict | None
    fact_check: dict | None
    model_used: str | None
    prompt_version: int | None
    reviewer_notes: str | None
    rating: int | None
    created_at: datetime
    updated_at: datetime
    reviewed_at: datetime | None
    sources: list[RawArticleDetail]


class ArticlePatch(BaseModel):
    headline: str | None = None
    dek: str | None = None
    body_md: str | None = None
    summary: str | None = None
    key_points: list[str] | None = None
    category: str | None = None
    tags: list[str] | None = None
    image_url: str | None = None
    image_credit: str | None = None
    reviewer_notes: str | None = None
    rating: Literal[-1, 0, 1] | None = None


class ReviewIn(BaseModel):
    action: Literal["approve", "reject", "publish", "reopen"]
    notes: str | None = None
    # Approve/publish a draft that still has check warnings (failed or stale fact check, too close to a
    # source). The override is recorded on the article.
    override: bool = False


class RegenerateIn(BaseModel):
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)


class ComposeIn(BaseModel):
    """Build one new draft from articles the editor ticked (they may come from different stories)."""

    raw_article_ids: list[int] = Field(min_length=1, max_length=50)
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)


# ---- Stories / pipeline ----------------------------------------------------
class ClusterOut(ORM):
    id: int
    title: str
    status: str
    first_seen: datetime
    updated_at: datetime
    article_count: int = 0
    outlets: list[str] = []
    generated_id: int | None = None
    generation_attempts: int = 0
    last_error: str | None = None
    articles: list[RawArticleOut] = []


class RunOut(ORM):
    id: int
    trigger: str
    status: str
    current_step: str | None
    started_at: datetime
    finished_at: datetime | None
    stats: dict | None
    errors: list | None


class PromptOut(ORM):
    key: str
    version: int
    system: str
    created_at: datetime


class PromptIn(BaseModel):
    system: str = Field(min_length=20)
