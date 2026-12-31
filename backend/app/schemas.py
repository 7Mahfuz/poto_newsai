import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator
from pydantic_core import PydanticCustomError


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    token: str
    email: str


# ---- Accounts ------------------------------------------------------------
Role = Literal["master", "admin", "user"]


def _clean_email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", v):
        raise PydanticCustomError("email", "Enter a full email address, like name@example.com")
    return v


def _clean_name(v: str) -> str:
    v = " ".join(v.split())
    if not 1 <= len(v) <= 120:
        raise PydanticCustomError("name", "Enter a name (up to 120 characters)")
    return v


def _check_password(v: str) -> str:
    if not 10 <= len(v) <= 200:
        raise PydanticCustomError("password", "The password needs at least 10 characters (200 at most)")
    return v


Email = Annotated[str, AfterValidator(_clean_email)]
PersonName = Annotated[str, AfterValidator(_clean_name)]
NewPassword = Annotated[str, AfterValidator(_check_password)]


class UserIn(BaseModel):
    email: Email
    name: PersonName
    role: Role = "user"
    password: NewPassword | None = None  # none: they get an email to choose their own


class UserPatch(BaseModel):
    email: Email | None = None
    name: PersonName | None = None
    role: Role | None = None
    active: bool | None = None
    password: NewPassword | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: NewPassword


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class SetPasswordIn(BaseModel):
    token: str = Field(max_length=2000)
    new_password: NewPassword


class MeOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    built_in: bool


class UserOut(ORM):
    id: int
    email: str
    name: str
    role: Role
    active: bool
    built_in: bool = False  # the account in the server settings: can't be changed in the app
    created_at: datetime | None = None
    last_login_at: datetime | None = None
    email_error: str | None = None  # the account was saved but the invite email was not sent

    @field_validator("created_at", "last_login_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return v.replace(tzinfo=timezone.utc) if v and v.tzinfo is None else v  # SQLite drops the time zone


# ---- Sources -------------------------------------------------------------
SourceType = Literal["rss", "website", "sitemap", "wordpress", "events", "youtube", "calendar", "newsletter"]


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


class OrgLinks(BaseModel):
    website: HttpUrl | None = None
    events: HttpUrl | None = None
    linkedin: HttpUrl | None = None
    facebook: HttpUrl | None = None
    youtube: HttpUrl | None = None


class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    org_type: str = Field("", max_length=120)
    links: OrgLinks = OrgLinks()
    note: str | None = Field(None, max_length=1000)
    group: Literal["core", "companies"] = "core"
    # Sender addresses or domains of its newsletters in the newsletter inbox, e.g. "tedcomd.com, news@tedco.md".
    newsletter_from: str | None = Field(None, max_length=300)


class OrgPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    org_type: str | None = Field(None, max_length=120)
    links: OrgLinks | None = None
    note: str | None = Field(None, max_length=1000)
    status: Literal["ready", "partial", "unusable", "blocked", "manual"] | None = None
    group: Literal["core", "companies"] | None = None
    newsletter_from: str | None = Field(None, max_length=300)


class SheetImportIn(BaseModel):
    filename: str = Field(max_length=300)
    data_base64: str


class ScanIn(BaseModel):
    org_ids: list[str] | None = None  # these organizations (overrides group)
    # Which list to scan: the Potomac24 organizations (default, quick) or the covered companies (slow).
    group: Literal["core", "companies", "all"] = "core"


class SourceScanIn(BaseModel):
    scope: Literal["saved", "suggested"] = "saved"  # your active sources, or the free public starter feeds


class ScanItem(BaseModel):
    url: str
    title: str
    summary: str | None = None
    published_at: datetime | None = None
    event_start: datetime | None = None
    image_url: str | None = None
    org_id: str
    org_name: str
    feed_id: str
    feed_label: str
    feed_url: str
    category: str = "General"
    channel: str | None = None
    # A draft already written from this headline (so it isn't written, and paid for, twice)
    article_id: int | None = None
    article_status: str | None = None


class ScanFeed(BaseModel):
    feed_id: str
    org_id: str
    org_name: str
    label: str
    channel: str | None = None
    type: str
    url: str
    added: bool
    ok: bool
    count: int
    method: str | None = None
    error: str | None = None


class ScanOut(BaseModel):
    scanned_at: datetime
    items: list[ScanItem]
    events: list[ScanItem]
    feeds: list[ScanFeed]


class ReadIn(BaseModel):
    url: HttpUrl


class ReadOut(BaseModel):
    ok: bool
    url: str
    title: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    text: str | None = None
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
    # Links found in the page: [{"url", "text", "kind": apply | register | source | link}]; None = never read
    links: list[dict] | None = None
    # The page's or post's other photos: [{"url", "alt"}]; None = never read
    images: list[dict] | None = None


StoryType = Literal["news", "event", "funding", "pitch"]


class ArticleCard(ORM):
    id: int
    headline: str
    dek: str | None
    summary: str | None
    category: str
    tags: list | None
    image_url: str | None
    p24_categories: list | None = None
    status: str
    originality_score: float | None
    fact_verdict: str | None = None
    needs: str = "text"  # ready | photo | text: what is still open before approving (services/review_state.py)
    source_names: list[str] = []
    source_count: int = 0
    # The source pages' own headlines, newest first: [{"source": outlet, "title", "url"}]
    source_headlines: list[dict] = []
    # Sources that are LinkedIn/Facebook/Instagram posts: [{"platform": "linkedin", "url": ...}]
    social_posts: list[dict] = []
    website_url: str | None = None  # a source that is a website page, not a social post (badge "Website")
    # Newest publish time among the sources (None when no source gave one); created_at is when we drafted it.
    source_published_at: datetime | None = None
    story_type: str = "news"  # news | event | funding | pitch: the badge
    stream: str = "p24"  # p24 | general | medtech
    region: str | None = None  # general news: DC | MD | VA | PA
    # How to apply / register, from the sources: [{"url", "text", "kind"}]
    apply_links: list[dict] = []
    link_count: int = 0  # source pages plus the links found in them
    # Deadline and event day: [{"label", "at", "date_only", "time"?, "kind": deadline | event, "what"}]
    key_dates: list[dict] = []
    word_count: int = 0  # words in the story's body
    created_at: datetime
    # Who opened it: [{"name", "you", "first_at", "last_at", "checked"}], latest first (services/article_views.py)
    opened_by: list[dict] = []
    checked: bool = False  # a draft somebody opened: the Checked tab


class ArticleDetail(ORM):
    id: int
    cluster_id: int | None
    stream: str = "p24"  # p24 | general | medtech: which review page it belongs to
    region: str | None = None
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
    p24_categories: list | None = None
    story_type: str = "news"
    key_dates: list[dict] = []
    word_count: int = 0  # words in the story's body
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
    wordpress: dict | None = None  # {"post_id", "edit_url", "sent_at"}: sent to potomac24.com as a draft
    sources: list[RawArticleDetail]

    @field_validator("image_candidates")
    @classmethod
    def _hide_who_confirmed(cls, v: list | None) -> list | None:
        """Admins and users don't learn that a master admin exists, also not from what one did."""
        from app.auth import is_hidden

        return v and [{k: x for k, x in c.items() if k != "rights_confirmed_by"}
                      if isinstance(c, dict) and is_hidden(c.get("rights_confirmed_by")) else c for c in v]

    @field_validator("fact_check")
    @classmethod
    def _hide_who_overrode(cls, v: dict | None) -> dict | None:
        from app.auth import is_hidden

        if not v or not any(is_hidden(o.get("by")) for o in v.get("overrides") or []):
            return v
        return {**v, "overrides": [{**o, "by": "the newsroom"} if is_hidden(o.get("by")) else o for o in v["overrides"]]}


class ArticlePatch(BaseModel):
    headline: str | None = None
    dek: str | None = None
    body_md: str | None = None
    summary: str | None = None
    key_points: list[str] | None = None
    category: str | None = None
    # potomac24.com categories, main one first (names from GET /api/desk/categories)
    p24_categories: list[str] | None = Field(None, max_length=3)
    story_type: StoryType | None = None
    tags: list[str] | None = None
    image_url: str | None = None
    image_credit: str | None = None
    # The editor confirms the newsroom has rights to the current image (an outlet's photo or a remake of one).
    image_rights_confirmed: bool | None = None
    # Which picture that is about: one placed in the story. Not given: the main picture.
    image_rights_url: str | None = Field(None, max_length=2000)
    # Or several at once: a source's photos, all by the same owner.
    image_rights_urls: list[str] | None = Field(None, max_length=60)
    reviewer_notes: str | None = None
    rating: Literal[-1, 0, 1] | None = None


class ReviewIn(BaseModel):
    action: Literal["approve", "reject", "publish", "reopen"]
    notes: str | None = None
    # Approve/publish a draft that still has check warnings (failed or stale fact check, too close to a
    # source). The override is recorded on the article.
    override: bool = False


class HeadlineIdea(BaseModel):
    headline: str
    dek: str | None = None
    angle: str | None = None


class HeadlineIdeasOut(BaseModel):
    options: list[HeadlineIdea]


class PolishIn(BaseModel):
    action: Literal["shorter", "longer", "simpler", "formal", "tighten"]
    note: str | None = Field(None, max_length=300)
    body_md: str | None = Field(None, max_length=60000)  # unsaved text from the editor; default: the saved body


class PolishOut(BaseModel):
    body_md: str
    summary_of_changes: str | None = None
    model: str | None = None


class ImageSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=100)


class ImageGenerateIn(BaseModel):
    """A new AI picture for the draft from the editor's description."""

    description: str = Field(min_length=3, max_length=600)
    image_text: str | None = Field(None, max_length=60)  # words to letter onto the picture; empty: no text
    design: str | None = Field(None, max_length=20)  # border / frame / layout: an image_edit.DESIGNS key
    check: bool = True  # Claude checks the new picture and redraws it once when something is wrong (when set up)


class ImageUploadIn(BaseModel):
    """Use a photo the editor uploaded (POST /api/uploads) as the draft's image."""

    upload_id: str = Field(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")
    credit: str | None = Field(None, max_length=300)
    select: bool = True  # make it the main picture; False: only add it to the list (for a place in the story)


class ImageTextIn(BaseModel):
    """Put the editor's exact words on one of the draft's pictures (no AI)."""

    source_url: str = Field(min_length=1, max_length=1500)  # must be in the draft's image list
    text: str = Field(min_length=1, max_length=120)
    position: str = Field("bottom", pattern="^(top|bottom)$")
    show_credit: bool = True  # also print the photo's credit in a corner


class ImageRemakeIn(BaseModel):
    """Remake one of the draft's photos with AI, following the editor's instruction."""

    source_url: str = Field(min_length=1, max_length=1500)  # must be in the draft's image list
    image_text: str | None = Field(None, max_length=60)  # words to letter onto the picture; empty: no text
    instruction: str = Field(min_length=3, max_length=400)


class RegenerateIn(BaseModel):
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)
    # Length of the rewritten story's body, in words (both or either; replaces the tone's length).
    min_words: int | None = Field(None, ge=50, le=3000)
    max_words: int | None = Field(None, ge=50, le=3000)
    # Search the story on the web first (Google through Apify and the other searches that are on), read the pages
    # that tell the same story, add them to the sources and write from all of them.
    use_web: bool = False

    @model_validator(mode="after")
    def _range(self):
        if self.min_words and self.max_words and self.min_words > self.max_words:
            raise ValueError("The smallest word count is bigger than the largest. Swap them.")
        return self


class ComposeIn(BaseModel):
    """Build one new draft from articles the editor ticked (they may come from different stories)."""

    raw_article_ids: list[int] = Field(min_length=1, max_length=50)
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)


class PickedItem(BaseModel):
    url: HttpUrl
    title: str = Field(min_length=1, max_length=800)
    outlet: str = Field(min_length=1, max_length=200)  # who published it, credited in the draft
    feed_url: str | None = None  # the feed it was found in (links it to a saved source if there is one)
    category: str = "General"
    summary: str | None = Field(None, max_length=2000)
    published_at: datetime | None = None
    image_url: str | None = None


class ComposePickedIn(BaseModel):
    """Write one draft from articles ticked in a scan (they don't need to be saved first)."""

    items: list[PickedItem] = Field(min_length=1, max_length=8)
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)
    # Write it even though a draft from the same articles exists (the editor chose "Write again").
    force: bool = False


class SkippedPick(BaseModel):
    url: str
    title: str
    reason: str


class DraftJobOut(ORM):
    id: int
    title: str
    status: str  # queued | running | waiting (AI rate-limited; starts again by itself) | done | failed
    step: str | None  # reading | writing
    retry_at: datetime | None = None  # waiting: starts again after this (once the other stories are done)
    ai_waits: int = 0
    article_id: int | None
    headline: str | None
    used: int
    picked: int = 0
    origin: str = "picks"  # picks (articles from a scan) | cards (Funding / Pitch competitions) | workspace | signals (Scoop Radar)
    stream: str = "p24"  # whose review page lists it: p24 | general | medtech
    skipped: list[SkippedPick] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @field_validator("created_at", "started_at", "finished_at", "retry_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        # SQLite hands back naive datetimes; without an offset the browser would read them as local time.
        return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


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
    # Living stories: the published article, articles that arrived after it was published, and an update
    # draft already written for them (if any).
    published_id: int | None = None
    published_at: datetime | None = None
    new_since_published: int = 0
    update_draft_id: int | None = None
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
