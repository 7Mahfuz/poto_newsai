"""Daily desk: the news run over the Potomac24 list.

Automatic news is OFF by default (owner's decision 2026-12-18): nothing is read or written by itself. Editors pick
the organizations and press Refresh news / Get news / Check now. When "Automatic news" is switched on in Settings,
every hour it scans the list's organizations (the main list, not the covered companies), keeps each new item
once, and sorts it into News, Events or Funding. Fresh items (published in the last DESK_LOOKBACK_HOURS, or an
event coming up) get a draft written automatically:

1. the item's page is read in full (an event page that has no article text is written from its listing),
2. the usual writer, originality check, fact check and photo search run,
3. the AI files the draft under potomac24.com categories and describes a picture,
4. a picture is generated from that description (free Cloudflare Workers AI), next to the outlet's own photo.

The draft then waits in the Review queue. Older or undated items are kept as "older": an editor can have one
written from the Daily desk page.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, DeskItem, GeneratedArticle, RawArticle, Upload, as_utc
from app.services import image_edit, p24_categories, story_type
from app.services import potomac24_list as p24
from app.services.extract import content_hash
from app.services.llm.router import LLMError, get_router
from app.services.picked import Pick, _source_for, store_picks
from app.services.prompts_store import get_active
from app.services.writer import generate_from_sources

log = logging.getLogger(__name__)

SECTIONS = ("news", "events", "funding")
FREE_SOURCES_KEY = "free_sources_enabled"
AUTO_NEWS_KEY = "auto_news_enabled"
MAX_ATTEMPTS = 3  # automatic tries for an item whose draft failed (AI busy, page down); then it waits for an editor
EVENT_HORIZON = timedelta(days=60)  # events further out than this are listed but not written yet
DUPLICATE_WINDOW = timedelta(days=7)  # the same headline from two feeds (own site and Bing mentions) is one story
STUCK_AFTER = timedelta(minutes=45)  # an item "writing" this long was lost (the run was killed)
MIN_EVENT_TEXT = 160  # characters of event details needed to write a listing-based event brief

try:
    EASTERN = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001 - no time zone data on this machine: Eastern standard time is close enough
    EASTERN = timezone(timedelta(hours=-5), "ET")

_FUNDING = re.compile(
    r"\b(rais(?:e|es|ed|ing)\s+(?:\$|\d)|\$\s?\d[\d.,]*\s*(?:million|billion|m\b|k\b)|funding|funded|grants?\b|"
    r"granted|investment|investors?|invests?|seed round|pre-seed|series [a-e]\b|venture capital|loan fund|"
    r"financing|sbir|sttr|prize money)",
    re.I,
)
_EVENT = re.compile(
    r"\b(webinar|workshop|summit|conference|meetup|pitch (?:competition|night|day)|demo day|hackathon|"
    r"networking (?:event|night|reception)|register now|join us)\b",
    re.I,
)


class DeskSkip(Exception):
    """The item can't be written (no readable text): it is kept as skipped with this reason."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- The free-sources switch ------------------------------------------------------------------------------
def free_sources_enabled(db: Session) -> bool:
    """Whether the hourly run also reads the free public sources (Sources page) and clusters them into stories.
    Off by default: NewsAI works from the Potomac24 list."""
    row = db.get(AppSetting, FREE_SOURCES_KEY)
    return bool(row and row.value is True)


def set_free_sources(db: Session, on: bool) -> None:
    row = db.get(AppSetting, FREE_SOURCES_KEY)
    if row is None:
        db.add(AppSetting(key=FREE_SOURCES_KEY, value=bool(on)))
    else:
        row.value = bool(on)
    db.commit()


# ---- The automatic-news switch ------------------------------------------------------------------------------
def auto_news_enabled(db: Session) -> bool:
    """Whether news is read and drafts are written by themselves (the hourly run, the GitHub cron, an external cron,
    Scoop Radar's checks). Off by default: editors choose the organizations and press the buttons."""
    row = db.get(AppSetting, AUTO_NEWS_KEY)
    return bool(row and row.value is True)


def set_auto_news(db: Session, on: bool) -> None:
    row = db.get(AppSetting, AUTO_NEWS_KEY)
    if row is None:
        db.add(AppSetting(key=AUTO_NEWS_KEY, value=bool(on)))
    else:
        row.value = bool(on)
    db.commit()
    if not on:
        park_queued(db)


# ---- Sorting ----------------------------------------------------------------------------------------------
def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())[:200]


def classify(item: dict) -> str:
    """news | events | funding, from what the feed says (the AI can still move a news item after writing)."""
    if item.get("event_start") or item.get("channel") == "events":
        return "events"
    text = f"{item.get('title') or ''} {item.get('summary') or ''}"
    if _FUNDING.search(text):
        return "funding"
    if _EVENT.search(item.get("title") or ""):
        return "events"
    return "news"


def is_fresh(item: dict, now: datetime, lookback: timedelta) -> bool:
    """Written automatically: an upcoming event (within EVENT_HORIZON), or news published within `lookback`.
    Undated news is never written automatically: an old page can look new to a scraper."""
    start = item.get("event_start")
    if start:
        return now <= as_utc(start) <= now + EVENT_HORIZON
    pub = item.get("published_at")
    if pub is None:
        return False
    pub = as_utc(pub)
    return now - lookback <= pub <= now + timedelta(hours=2)


def eastern_day(dt: datetime):
    return as_utc(dt).astimezone(EASTERN).date()


def day_bounds(day) -> tuple[datetime, datetime]:
    """UTC [start, end) of a calendar day in Eastern time (the newsroom's day)."""
    start = datetime(day.year, day.month, day.day, tzinfo=EASTERN)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


# ---- Step 1: scan the list and keep new items -------------------------------------------------------------
def main_list(db: Session) -> list[dict]:
    """The organizations the hourly run reads: the main Potomac24 list (not the covered companies)."""
    return [o for o in p24.load(db)["organizations"] if (o.get("group") or "core") == "core" and o.get("feeds")]


def collect(db: Session, scan_result: dict, now: datetime | None = None, *, stream: str = "p24",
            regions: dict[str, str] | None = None, queue_fresh: bool | None = None) -> dict:
    """Store every item not seen before. Returns counts. Website news that a LinkedIn/Facebook post on the desk
    already covered joins that post's item (one story, both badges) instead of becoming a second item.

    stream "general": regional news websites (General Daily Desk); `regions` maps an outlet's org_id to its state.
    A general story whose headline is already on the desk (from either stream) is kept as a duplicate.

    queue_fresh: fresh items are queued for the next run to write. None = only while automatic news is on; otherwise
    they are listed as "older" (Write draft), and Refresh news writes the chosen days itself."""
    from app.services import social_posts

    s = get_settings()
    now = now or _now()
    general = stream == "general"
    lookback = timedelta(hours={"general": s.general_lookback_hours, "medtech": s.medtech_lookback_hours}.get(stream, s.desk_lookback_hours))
    regions = regions or {}
    if queue_fresh is None:
        queue_fresh = auto_news_enabled(db)
    if general and not s.general_auto:
        queue_fresh = False  # General News: "Get news" writes the chosen days
    if stream == "medtech" and not s.medtech_auto:
        queue_fresh = False
    items = list(scan_result.get("items") or []) + list(scan_result.get("events") or [])
    stats = {"found": len(items), "new": 0, "queued": 0, "older": 0, "duplicates": 0, "joined_posts": 0}
    if not items:
        return stats
    urls = [i["url"][:1500] for i in items]
    known: set[str] = set()
    for n in range(0, len(urls), 400):
        known |= set(db.scalars(select(DeskItem.url).where(DeskItem.url.in_(urls[n : n + 400]))))
    recent_titles = set(
        db.scalars(select(DeskItem.title_key).where(DeskItem.found_at >= now - DUPLICATE_WINDOW))
    )
    for item in items:
        url = item["url"][:1500]
        if url in known:
            continue
        known.add(url)
        key = title_key(item.get("title") or url)
        # A post on the desk with the same story first: its headline is often the post's first line too.
        post_item = None if general else social_posts.match_post_item(db, item, now)
        if post_item is not None and post_item.article_id and not social_posts.join_page_to_written_post(
            db, post_item, url, (item.get("title") or "")[:300]
        ):
            post_item = None  # its draft is written and this page isn't checked to be its story: a story of its own
        extra = {k: v for k, v in (item.get("extra") or {}).items() if v} or None
        if post_item is not None:
            # Same story as a post already on the desk: the post's item gets this page as its website source.
            px = dict(post_item.extra or {})
            px["websites"] = [*(px.get("websites") or []), {"url": url, "title": (item.get("title") or "")[:300]}]
            post_item.extra = px
            if post_item.status == "older" and post_item.article_id is None and is_fresh(item, now, lookback):
                post_item.status, post_item.error = "queued", None  # now there is an article to write from
            status = "duplicate"
            extra = {**(extra or {}), "merged_into": post_item.id}
            stats["duplicates"] += 1
            stats["joined_posts"] += 1
        elif key and key in recent_titles:
            status = "duplicate"
            stats["duplicates"] += 1
        elif queue_fresh and is_fresh(item, now, lookback):
            # Without automatic news: listed with Write draft; Refresh news / Get news writes the chosen days.
            status = "queued"
            stats["queued"] += 1
        else:
            status = "older"
            stats["older"] += 1
        recent_titles.add(key)
        db.add(
            DeskItem(
                url=url,
                title=(item.get("title") or url)[:800],
                title_key=key,
                summary=item.get("summary"),
                org_id=item.get("org_id"),
                org_name=(item.get("org_name") or ("General news" if general else "Maryland MedTech" if stream == "medtech" else "Potomac24 list"))[:300],
                stream=stream,
                region=regions.get(item.get("org_id") or ""),
                feed_url=(item.get("feed_url") or None) and item["feed_url"][:1500],
                channel=item.get("channel"),
                section=classify(item),
                published_at=item.get("published_at"),
                event_start=item.get("event_start"),
                image_url=(item.get("image_url") or None) and item["image_url"][:1500],
                extra=extra,
                status=status,
                error=f"Same story as the {social_posts.LABEL.get(post_item.channel, 'social')} post “{post_item.title[:200]}”: "
                "added to it as its website source." if post_item is not None else None,
                attempts=0,
                found_at=now,
            )
        )
        stats["new"] += 1
    db.commit()
    return stats


def org_choices(db: Session, stream: str = "p24") -> list[dict]:
    """The organizations an editor can choose to read (Refresh news / Get news / Get social posts), by name."""
    from app.services import general_news, social_posts

    if stream == "general":
        rows = [{"id": o["id"], "name": o["name"], "region": o["region"], "kind": o["kind"], "feeds": 1, "linkedin": False, "facebook": False}
                for o in general_news.organizations()]
    elif stream == "medtech":
        from app.services import medtech_news

        rows = [{"id": o["id"], "name": o["name"], "region": None, "kind": o["kind"], "feeds": len(o["feeds"]),
                 "linkedin": "linkedin" in o["links"], "facebook": "facebook" in o["links"], "logo": o["logo"]}
                for o in medtech_news.organizations(db) if medtech_news.readable(o)]
    else:
        social = {p: {x["org_id"] for x in v} for p, v in social_posts.pages(db).items()}
        rows = [{"id": o["id"], "name": o.get("name") or o["id"], "region": None, "feeds": len(o.get("feeds") or []),
                 "linkedin": o["id"] in social["linkedin"], "facebook": o["id"] in social["facebook"]}
                for o in p24.load(db)["organizations"]
                if (o.get("group") or "core") == "core" and o.get("id") and (o.get("feeds") or o["id"] in social["linkedin"] | social["facebook"])]
    return sorted(rows, key=lambda r: r["name"].lower())


def org_drafts(db: Session, stream: str = "p24") -> dict:
    """The organization cards on the review page: every organization on the list with how many drafts are waiting in
    review (all days) and when its newest was written. "other": drafts from none of them (recordings, transcripts,
    funding cards, organizations taken off the list)."""
    from app.services import org_images

    waiting = (GeneratedArticle.stream == stream, GeneratedArticle.status == "draft")
    found = {
        org_id: (n, latest)
        for org_id, n, latest in db.execute(
            select(DeskItem.org_id, func.count(func.distinct(GeneratedArticle.id)), func.max(GeneratedArticle.created_at))
            .join(GeneratedArticle, GeneratedArticle.id == DeskItem.article_id)
            .where(*waiting, DeskItem.org_id.is_not(None))
            .group_by(DeskItem.org_id)
        )
    }
    logos = org_images.logos(db)
    orgs = []
    for o in org_choices(db, stream):
        n, latest = found.get(o["id"], (0, None))
        orgs.append({"id": o["id"], "name": o["name"], "region": o["region"], "logo": logos.get(o["id"]) or o.get("logo"), "drafts": n,
                     "latest_at": as_utc(latest).isoformat() if latest else None})
    orgs.sort(key=lambda o: (-o["drafts"], o["name"].lower()))
    total = db.scalar(select(func.count(GeneratedArticle.id)).where(*waiting)) or 0
    from_list = db.scalar(
        select(func.count(func.distinct(GeneratedArticle.id)))
        .join(DeskItem, DeskItem.article_id == GeneratedArticle.id)
        .where(*waiting, DeskItem.org_id.in_([o["id"] for o in orgs]))
    ) or 0
    return {"stream": stream, "orgs": orgs, "total": total, "other": total - from_list}


def chosen_orgs(db: Session, stream: str, org_ids) -> tuple[set[str] | None, list[str]]:
    """(the chosen organization ids, their names) or (None, []) for all of them. Unknown ids are ignored; ValueError
    when none of the chosen ones is on the list any more."""
    if not org_ids:
        return None, []
    known = {o["id"]: o["name"] for o in org_choices(db, stream)}
    ids = [i for i in dict.fromkeys(org_ids) if i in known]
    if not ids:
        raise ValueError("None of the chosen organizations is on the list any more. Pick them again.")
    return set(ids), [known[i] for i in ids]


def step_scan(db: Session, run_errors: list, org_ids: set[str] | None = None, queue_fresh: bool | None = None) -> dict:
    from app.services import potomac24_scan

    orgs = main_list(db)
    if org_ids is not None:
        orgs = [o for o in orgs if o["id"] in org_ids]
    if not orgs:
        if org_ids is None:
            run_errors.append({"step": "scan", "error": "The Potomac24 list has no organizations with feeds to read."})
        return {"orgs": 0, "found": 0, "new": 0, "queued": 0, "older": 0, "duplicates": 0}
    result = potomac24_scan.scan(orgs)
    p24.record_scan(db, result["feeds"])
    failing = [f for f in result["feeds"] if not f["ok"] and f.get("error") and "no items" not in f["error"]]
    for f in failing[:10]:
        run_errors.append({"step": "scan", "source": f"{f['org_name']}: {f['label']}", "error": f["error"]})
    stats = collect(db, result, queue_fresh=queue_fresh)
    stats["orgs"] = len(orgs)
    stats["feeds"] = len(result["feeds"])
    return stats


def step_scan_general(db: Session, run_errors: list, org_ids: set[str] | None = None) -> dict:
    """The General News websites (DC, MD, VA, PA), after the Potomac24 list. org_ids: only those outlets."""
    from app.services import general_news, medtech_news, potomac24_scan

    orgs = [o for o in general_news.organizations() if org_ids is None or o["id"] in org_ids]
    if not orgs:
        return {"orgs": 0, "found": 0, "new": 0, "queued": 0, "older": 0, "duplicates": 0}
    result = potomac24_scan.scan(orgs)
    result["items"] = [i for i in result.get("items") or [] if general_news.is_story(i)]
    # Several university and government news pages list no dates, and undated news is never written.
    medtech_news.add_dates(db, result["items"], general_news.DATED_PER_FEED, general_news.DATED_PER_SCAN)
    failing = [f for f in result["feeds"] if not f["ok"] and f.get("error") and "no items" not in f["error"]]
    for f in failing[:10]:
        run_errors.append({"step": "general_scan", "source": f["org_name"], "error": f["error"]})
    stats = collect(db, result, stream="general", regions=general_news.regions_by_org())
    stats["orgs"] = len(orgs)
    stats["feeds"] = len(result["feeds"])
    return stats


# ---- Step 2: write drafts ---------------------------------------------------------------------------------
def _pick(item: DeskItem) -> Pick:
    # News mentions are other outlets' articles about the organization: credit the outlet (wbaltv.com), not the
    # organization, so the source card and photo credit name who really published it.
    outlet = item.org_name
    if item.channel == "mentions":
        outlet = (urlparse(item.url).hostname or "").removeprefix("www.") or item.org_name
    return Pick(
        url=item.url, title=item.title, outlet=outlet, feed_url=item.feed_url, category="Business",
        summary=item.summary, published_at=item.published_at, image_url=item.image_url,
    )


def _event_source(db: Session, item: DeskItem) -> RawArticle | None:
    """An event page often has no article text: write the brief from the listing's own details instead."""
    text = _event_text(item)
    if len(text) < MIN_EVENT_TEXT:
        return None
    existing = db.scalar(select(RawArticle).where(RawArticle.url == item.url))
    if existing is not None:
        existing.text, existing.content_hash, existing.status = text, content_hash(text), "picked"
        existing.links = existing.links or _event_links(item)
        return existing
    src = _source_for(db, _pick(item))
    raw = RawArticle(
        source_id=src.id, url=item.url, title=item.title[:800], published_at=item.published_at,
        feed_summary=item.summary, text=text, image_url=item.image_url, content_hash=content_hash(text), status="picked",
        links=_event_links(item),
    )
    raw.source = src
    db.add(raw)
    db.flush()
    return raw


def _event_links(item: DeskItem) -> list[dict]:
    """An event written from its listing: the event page is where readers register."""
    return [{"url": item.url, "text": "Event page and registration", "kind": "register"}]


def _event_text(item: DeskItem) -> str:
    ex = item.extra or {}
    lines = [item.title]
    if item.event_start:
        when = as_utc(item.event_start).astimezone(EASTERN)
        day = f"{when:%A, %B} {when.day}, {when.year}"
        clock = f"{(when.hour % 12) or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"
        lines.append(f"Date: {day}" if ex.get("event_all_day") else f"Date and time: {day}, {clock} Eastern")
    if ex.get("event_location"):
        lines.append(f"Location: {ex['event_location']}")
    lines.append(f"Organizer: {ex.get('event_organizer') or item.org_name}")
    lines.append(f"Event page and registration: {item.url}")
    for part in (ex.get("event_description"), item.summary):
        if part and part not in lines:
            lines.append(part)
    return "\n".join(lines)


def write_item(db: Session, item: DeskItem, cats: list[dict] | None = None, base_url: str | None = None) -> GeneratedArticle:
    """Write, file and illustrate a draft for one item. Raises DeskSkip when there is nothing to write from.

    An item made from a LinkedIn/Facebook post is written from its linked article and the post; posts merged
    into a regular item (the same story) are added to its sources."""
    from app.services import social_posts

    coverage = None  # a website story's same story from other sources (DESK_COVERAGE_SEARCH)
    if (item.extra or {}).get("post"):
        try:
            sources, source_check = social_posts.sources_for_post_item(db, item)
        except DeskSkip:
            db.rollback()
            raise
    else:
        # A site that turns the app away (a bot block, robots.txt) is read through Apify instead.
        sources, skipped = store_picks(db, [_pick(item)], via_apify=True)
        if not sources and item.section == "events":
            ev = _event_source(db, item)
            sources = [ev] if ev else []
        posts, left_out = social_posts.attached_sources(db, item, sources)
        source_check = {"left_out": left_out, "found_on_web": None}
        if sources and (sources[0].url or "").startswith("http"):
            # The article's own documents (the report it links to, the program's page): read and checked like a
            # post's links, combined into the draft (a program page only as background).
            linked, background, rows = social_posts.story_link_pages(db, item, sources[0], source_check)
            sources += linked
            if rows:
                source_check["post_links"] = rows
            if background:
                source_check["background"] = background
        if not sources and not any(len(p.text or "") >= social_posts.MIN_POST_TEXT for p in posts):
            db.rollback()
            reason = skipped[0].reason if skipped else "no readable text"
            raise DeskSkip(f"Not written: {reason}.")
        sources += posts
        db.commit()  # the story's own page is kept whatever the search below does
        coverage = _coverage(db, item, sources)
        if coverage:
            sources += coverage.pop("read")
    db.commit()  # keep the stored page even if the AI fails, so a retry doesn't download it again
    note = social_posts.style_note(sources, p24=item.stream != "general", background=source_check.get("background"))
    if item.stream == "general":
        from app.services.general_news import ANGLE_NOTE

        note = f"{ANGLE_NOTE} {note or ''}".strip()
    gen = generate_from_sources(db, sources, style_note=note)
    if coverage:
        # Research card: what was searched and found; their photos are offered (not chosen, rights to confirm).
        from app.services import web_check

        coverage["photos_added"] = add_photos(gen, web_check.coverage_photos(coverage, {s.image_url for s in sources if s.image_url}))
        gen.fact_check = {**(gen.fact_check or {}), "web_check": coverage}
        db.commit()
    if (item.stream or "p24") != "p24":  # its own review page (General News also by state)
        gen.stream, gen.region = item.stream, item.region
        db.commit()
    if (source_check["left_out"] or source_check["found_on_web"] or source_check.get("on_web") or source_check.get("search")
            or source_check.get("post_links") or source_check.get("background")):
        # Shown on the Review page: what the double checks left out, a page found on the web, what became of each
        # link the post shares (rewrites use "background" again).
        gen.fact_check = {**(gen.fact_check or {}), "source_check": source_check}
        db.commit()
    if cats is None:
        cats, _ = p24_categories.load(db)
    file_article(db, gen, item, cats, base_url=base_url)
    return gen


def _coverage(db: Session, item: DeskItem, sources: list[RawArticle]) -> dict | None:
    """The same story from other sources, for a website story's first draft (DESK_COVERAGE_SEARCH): search it on
    the web (Google through Apify and every other search that is on), read the pages that tell the same story.
    Returns the web check with "read": the stored pages to write from too; None when not searched. Events are
    left alone (listings and calendars aren't stories). Never fails the draft."""
    from app.services import web_check, websearch

    page = next((s for s in sources if (s.url or "").startswith("http") and s.text), None)
    if (not get_settings().desk_coverage_search or page is None or item.section == "events"
            or not any(websearch.configured(p) for p in websearch.PROVIDERS)):
        return None
    try:
        res = web_check.coverage(page.title or item.title, page.published_at or item.published_at, item.org_name, sources)
        read, failed = web_check.read_pages(db, res.pop("to_add"))
    except Exception as e:  # noqa: BLE001 - other coverage is a bonus
        db.rollback()
        log.info("Desk item %s: other coverage not searched (%s)", item.id, e)
        return None
    res["read"] = [r for r in read if r not in sources]
    res["added"] = [{"url": r.url, "title": r.title, "outlet": web_check._host(r.url)} for r in res["read"]]
    res["not_added"] = failed
    log.info("Desk item %s: %d same-story pages from other sources", item.id, len(res["read"]))
    return res


def _ask_tags(db: Session, gen: GeneratedArticle, item: DeskItem, cats: list[dict]) -> dict:
    prompt = get_active(db, "desk_tags")
    user = (
        f"HEADLINE: {gen.headline}\nDEK: {gen.dek or ''}\nSUMMARY: {gen.summary or ''}\n"
        f"ORGANIZATION: {item.org_name}\n\nCATEGORIES:\n{p24_categories.prompt_list(cats)}"
    )
    try:
        data, _ = get_router().complete_json("desk_tags", prompt.system, user)
        return data
    except LLMError as e:
        log.info("Desk item %s: filing answer unavailable (%s); using the section's category", item.id, e)
        return {}


def file_article(db: Session, gen: GeneratedArticle, item: DeskItem, cats: list[dict], base_url: str | None = None) -> None:
    """Categories and section from the AI, then the story's real pictures and its news card (story_pictures).
    No AI picture is made on its own: the editor asks for one in Review."""
    tags = _ask_tags(db, gen, item, cats)
    # The filing answer first; if it gave none, what the writer chose while writing.
    categories = p24_categories.normalize(tags.get("categories"), cats) or p24_categories.normalize(gen.p24_categories, cats)
    section = item.section
    if not item.event_start:  # a dated event stays an event; otherwise the AI, who read the story, decides
        ai_section = tags.get("section") if tags.get("section") in SECTIONS else None
        section = ai_section or p24_categories.section_for(categories) or section
    default = p24_categories.SECTION_DEFAULT[section]
    if not categories:
        categories = [default]
    elif section != "news" and p24_categories.section_for(categories) != section:
        categories = [default, *categories][: p24_categories.MAX_PER_ARTICLE]
    gen.p24_categories = categories
    item.section = section
    gen.story_type = story_type.from_section(section, item.title, gen.headline, categories=categories)
    db.commit()

    story_pictures(db, gen, item, base_url)


def _quick_searches() -> list[str]:
    """The free, fast searches that are on (not Google through Apify: a minute and credit for each draft)."""
    from app.services import websearch

    return [p for p in websearch.order() if p != "apify_google" and websearch.configured(p)]


def org_entry(db: Session, org_id: str | None) -> dict | None:
    if not org_id:
        return None
    if org_id.startswith("medtech-"):
        from app.services import medtech_news

        return medtech_news.find(db, org_id)
    return next((o for o in p24.load(db).get("organizations") or [] if o.get("id") == org_id), None)


def story_pictures(db: Session, gen: GeneratedArticle, item: DeskItem, base_url: str | None = None) -> None:
    """A desk draft's real pictures and its news card: the post's other photos, the organization's website
    photo, and the card redrawn with the organization's logo and the story's category. The card is shown when
    the story has no photo of its own (or the card was showing). Never fails the draft."""
    from app.services import images, news_card, org_images
    from app.services.writer import card_label

    note = (item.extra or {}).get("post") or {}
    org = org_entry(db, item.org_id)
    website = ((org or {}).get("links") or {}).get("website")
    try:
        pics = org_images.lookup(db, item.org_id, website)
    except Exception as e:  # noqa: BLE001 - pictures are a bonus
        log.info("Desk item %s: organization pictures not found (%s)", item.id, e)
        pics = {"logo": None, "photo": None}
    cands = list(gen.image_candidates or [])
    known = {c.get("url") for c in cands}
    extra = []
    for url in note.get("images") or []:  # a post can carry several photos; the first is usually there already
        if url and url not in known:
            known.add(url)
            extra.append(images.source_candidate(url, item.org_name, item.url))
    # The same story on other outlets' pages: their photos are real pictures of it (rights to confirm, not chosen).
    from app.services import web_check

    search = ((gen.fact_check or {}).get("source_check") or {}).get("search") or {}
    for r in search.get("results") or []:
        if r.get("same_story") and r.get("image_url") and r["image_url"] not in known:
            known.add(r["image_url"])
            c = images.source_candidate(r["image_url"], r.get("outlet"), r["url"])
            c.update(provider="coverage", coverage_verdict="same")
            extra.append(c)
    has_real = any(c.get("provider") in ("source", "upload", "listing", "published") for c in cands + extra)
    searched = bool((gen.fact_check or {}).get("web_check"))  # other coverage was searched when it was written
    quick = _quick_searches() if not has_real and not note and not searched and get_settings().desk_web_search else []
    if quick:
        # A website story with no photo of its own: look for the same story elsewhere and offer its photos.
        try:
            src = sorted((s for s in gen.sources if s.url.startswith("http")), key=lambda s: s.published_at is None)
            headline = next((s.title for s in src if s.title), None) or gen.headline
            res = web_check.check(headline, item.published_at, item.org_name, own_urls=[s.url for s in src],
                                  providers=quick)
            for c in web_check.coverage_photos(res, known):
                known.add(c["url"])
                extra.append(c)
        except Exception as e:  # noqa: BLE001 - pictures are a bonus
            log.info("Desk item %s: no photos from other coverage (%s)", item.id, e)
    if pics.get("photo") and pics["photo"] not in known:
        c = images.source_candidate(pics["photo"], item.org_name, website)
        c.update(provider="company", credit=f"Photo: {item.org_name} website"[:300])
        extra.append(c)
    old_cards = [c for c in cands if c.get("provider") == "card"]
    showing_card = not gen.image_url or any(c["url"] == gen.image_url for c in old_cards)
    try:
        card = news_card.candidate(db, gen.headline, card_label(gen.p24_categories, gen.category),
                                   (org or {}).get("name") or item.org_name, note.get("logo_url") or pics.get("logo"), base_url)
    except news_card.CardError as e:
        log.info("Desk item %s: no news card (%s)", item.id, e)
        card = None
    rest = [c for c in cands if c.get("provider") != "card"] if card else cands
    real = [c for c in rest if not c.get("stock")]
    stock = [c for c in rest if c.get("stock")]
    gen.image_candidates = real + extra + ([card] if card else []) + stock
    if card:
        news_card.drop_uploads(db, old_cards, gen.body_md)
        if showing_card:
            gen.image_url, gen.image_credit = card["url"], card["credit"]
    db.commit()


def auto_picture(db: Session, gen: GeneratedArticle, description: str, base_url: str | None = None,
                 item_id: int | None = None) -> dict | None:
    """The draft's AI picture: a remake of the outlet's own photo (same subject, new shot) when there is one,
    else a picture drawn from the description. None when neither worked."""
    photo = next((c for c in gen.image_candidates or [] if c.get("provider") == "source"), None)
    if photo:
        try:
            out = image_edit.recreate(photo_bytes(db, photo["url"]), description)
            return remake_candidate(db, photo, out, "Re-created from the source photo", base_url)
        except image_edit.ImageEditError as e:
            log.info("Desk item %s: source photo not remade (%s); drawing one instead", item_id, e)
    try:
        return ai_image(db, description, base_url)
    except image_edit.ImageEditError as e:
        log.info("Desk item %s: no AI picture (%s)", item_id, e)
        return None


_UPLOAD_URL = re.compile(r"/api/uploads/([0-9a-f]{32})$")


def photo_bytes(db: Session, url: str) -> bytes:
    """The photo behind a picker URL: our own uploads straight from the database, others downloaded."""
    m = _UPLOAD_URL.search(url)
    if m:
        up = db.get(Upload, m.group(1))
        if up is None:
            raise image_edit.ImageEditError("That uploaded photo no longer exists. Pick another one.")
        return up.data
    return image_edit.download(url)


def _remake_credit(orig: dict) -> str:
    if orig.get("original_credit"):  # a remake of a remake: credit the first photo
        return orig["credit"]
    if orig.get("outlet"):
        return f"AI-edited image · based on a photo by {orig['outlet']}"
    return f"AI-edited image · based on {orig.get('credit') or 'an earlier photo'}"


def remake_candidate(db: Session, orig: dict, image: tuple[bytes, str], instruction: str,
                     base_url: str | None = None) -> dict:
    """Store a remade picture with the uploads and return it as an image candidate. It keeps the original's
    credit and rights status: a remake of an outlet's photo still needs the editor to confirm rights."""
    data, ctype = _compact(*image)
    up = Upload(id=uuid.uuid4().hex, filename="ai-remake.png" if ctype == "image/png" else "ai-remake.jpg",
                content_type=ctype, size=len(data), data=data)
    db.add(up)
    db.flush()
    url = upload_url(up.id, base_url)
    keep = {k: orig[k] for k in ("outlet", "link", "license") if orig.get(k)}
    return {
        **keep,
        "url": url,
        "thumb": url,
        "credit": _remake_credit(orig)[:300],
        "original_credit": orig.get("original_credit") or orig.get("credit"),
        "provider": "ai_edit",
        "safe": bool(orig.get("safe")),
        "ai_edited": True,
        "based_on": orig.get("based_on") or orig["url"],
        "instruction": instruction.strip(),
        "created_at": _now().isoformat(),
    }


def upload_url(upload_id: str, base_url: str | None = None) -> str:
    base = (base_url or get_settings().public_api_url or "").rstrip("/")
    return f"{base}/api/uploads/{upload_id}"


def _compact(data: bytes, ctype: str) -> tuple[bytes, str]:
    """AI pictures arrive as 600-700 KB files and are kept in the database: re-save them as ~150 KB JPEGs."""
    import io

    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        return data, ctype
    img.thumbnail((1200, 1200))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80, optimize=True, progressive=True)
    out = buf.getvalue()
    return (out, "image/jpeg") if len(out) < len(data) else (data, ctype)


def ai_image(db: Session, description: str, base_url: str | None = None, text: str | None = None,
             design: str | None = None) -> dict:
    """Generate a picture from `description` (lettered with `text`, if any; framed or laid out by `design`, an
    image_edit.DESIGNS key), store it with the uploads and return it as an image candidate."""
    text = image_edit.clean_text(text)
    design = design if design in image_edit.DESIGNS and design != "plain" else None
    data, ctype = _compact(*image_edit.generate(description, text=text, design=design))
    up = Upload(
        id=uuid.uuid4().hex, filename="ai-image.png" if ctype == "image/png" else "ai-image.jpg",
        content_type=ctype, size=len(data), data=data,
    )
    db.add(up)
    db.flush()
    url = upload_url(up.id, base_url)
    return {
        "url": url,
        "thumb": url,
        "credit": "AI-generated illustration",
        "provider": "ai_generated",
        "license": "AI-generated: not a photo of the event",
        "safe": True,
        "ai_generated": True,
        "instruction": description,
        **({"image_text": text} if text else {}),
        **({"design": design} if design else {}),
        "created_at": _now().isoformat(),
    }


def add_photos(gen: GeneratedArticle, cands: list[dict]) -> int:
    """Offer more real photos (not chosen): after the story's own pictures, before the news card and stock photos.
    Returns how many were new."""
    have = list(gen.image_candidates or [])
    known = {c.get("url") for c in have}
    new = [c for c in cands if c.get("url") and c["url"] not in known]
    if not new:
        return 0
    at = next((i for i, c in enumerate(have) if c.get("provider") == "card" or c.get("stock")), len(have))
    gen.image_candidates = have[:at] + new + have[at:]
    return len(new)


def add_candidate(gen: GeneratedArticle, cand: dict, *, select_if_empty: bool = False, select: bool = False) -> None:
    """Put a picture in the draft's image list: right after the outlet's photo when it is the default, else first."""
    existing = [c for c in gen.image_candidates or [] if c.get("url") != cand["url"]]
    at = 1 if existing and existing[0].get("url") == gen.image_url and not select else 0
    gen.image_candidates = existing[:at] + [cand] + existing[at:]
    if select or (select_if_empty and not gen.image_url):
        gen.image_url, gen.image_credit = cand["url"], cand["credit"]


def _due(db: Session, limit: int, now: datetime, stream: str = "p24") -> list[DeskItem]:
    retry = (DeskItem.status == "failed") & (DeskItem.attempts < MAX_ATTEMPTS) & (DeskItem.updated_at < now - timedelta(hours=1))
    stuck = (DeskItem.status == "writing") & (DeskItem.updated_at < now - STUCK_AFTER)
    rows = list(db.scalars(select(DeskItem).where(DeskItem.stream == stream, or_(DeskItem.status == "queued", retry, stuck))))
    if any(d.status == "writing" for d in rows):
        # A "writing" item whose draft job is still queued or waiting for the AI isn't stuck: leave it to that job.
        from app.models import DraftJob
        from app.services.draft_jobs import UNFINISHED

        busy = {(j.request or {}).get("desk_item_id") for j in db.scalars(select(DraftJob).where(DraftJob.status.in_(UNFINISHED)))}
        rows = [d for d in rows if not (d.status == "writing" and d.id in busy)]
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    # Newest news first, then the soonest events: the most time-sensitive stories get written first.
    rows.sort(key=lambda d: (d.event_start is not None, -(as_utc(d.published_at or d.found_at or oldest).timestamp())))
    return rows[:limit]


def friendly_error(e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    if ("rate" in low and "limit" in low) or "429" in msg or "quota" in low:
        return "The AI providers were busy (rate-limited). It will be tried again next hour."
    if "not configured" in low or "no ai keys" in low:
        return "No AI provider is configured on the server."
    return f"{type(e).__name__}: {msg}"[:500]


def _expire_general(db: Session, now: datetime) -> int:
    """General news not written within its lookback stays listed as "older" (Write draft), so the capped queue
    always works on the newest stories instead of a backlog."""
    cutoff = now - timedelta(hours=get_settings().general_lookback_hours)
    rows = [d for d in db.scalars(select(DeskItem).where(DeskItem.stream == "general", DeskItem.status == "queued"))
            if d.event_start is None and (d.published_at is None or as_utc(d.published_at) < cutoff)]
    for d in rows:
        d.status = "older"
    if rows:
        db.commit()
    return len(rows)


def park_general(db: Session) -> int:
    """General News without the hourly run: stories still queued from earlier hourly runs go back to the list
    (Write draft / Get news) instead of waiting under "Being written" for a run that won't write them."""
    return park_queued(db, "general")


def park_queued(db: Session, stream: str | None = None) -> int:
    """Without automatic news: items queued for a run that won't come go back to the list (Write draft / Refresh
    news) instead of waiting under "Being written". stream None: both streams."""
    q = select(DeskItem).where(DeskItem.status == "queued")
    if stream:
        q = q.where(DeskItem.stream == stream)
    rows = list(db.scalars(q))
    for d in rows:
        d.status = "older"
    if rows:
        db.commit()
    return len(rows)


def step_write(db: Session, run_errors: list, limit: int, stream: str = "p24") -> dict:
    from app.services.draft_jobs import is_ai_busy

    step = "write" if stream == "p24" else f"{stream}_write"
    stats = {"written": 0, "skipped": 0, "failed": 0, "waiting": 0}
    now = _now()
    queued = lambda: db.query(DeskItem).filter(DeskItem.stream == stream, DeskItem.status == "queued").count()  # noqa: E731
    if not any(p.available() for p in get_router().providers.values()):
        run_errors.append({"step": step, "error": "No AI keys configured (GEMINI_WEB_KEY / GEMINI_API_KEY / GROQ_API_KEY). Items are waiting."})
        stats["waiting"] = queued()
        return stats
    if stream == "general":
        stats["expired"] = _expire_general(db, now)
    cats, _ = p24_categories.load(db)
    for item in _due(db, limit, now, stream):
        item_id = item.id
        item.status, item.error = "writing", None
        db.commit()
        try:
            gen = write_item(db, item, cats)
        except DeskSkip as e:
            item = db.get(DeskItem, item_id)
            item.status, item.error = "skipped", str(e)
            db.commit()
            stats["skipped"] += 1
            continue
        except Exception as e:  # noqa: BLE001 - one item must never stop the run
            log.exception("Desk item %s failed", item_id)
            db.rollback()
            item = db.get(DeskItem, item_id)
            item.attempts = (item.attempts or 0) + 1
            item.status, item.error = "failed", friendly_error(e)
            db.commit()
            stats["failed"] += 1
            run_errors.append({"step": step, "source": item.title[:120], "error": item.error})
            if is_ai_busy(e):
                # The AI is rate-limited: the rest stay queued for the next run instead of failing one by one.
                stats["ai_busy"] = True
                break
            continue
        item = db.get(DeskItem, item_id)
        item.status, item.article_id, item.error = "drafted", gen.id, None
        db.commit()
        stats["written"] += 1
    stats["waiting"] = queued()
    return stats


# ---- Refresh chosen days (Review queue "Refresh news") ------------------------------------------------------
REFRESH_KEY = "desk_refresh"
MAX_REFRESH_DRAFTS = 30  # drafts started by one refresh; the rest stay on the desk under "Not written"
MAX_GENERAL_REFRESH_DRAFTS = 15  # General News: fewer, the free AI is shared with Potomac24
REFRESH_STUCK = timedelta(minutes=20)  # a refresh "running" this long was lost (the API restarted)
WRITABLE = ("queued", "older", "skipped", "failed")


class RefreshBusy(Exception):
    pass


def _refresh_key(stream: str) -> str:
    return REFRESH_KEY if stream == "p24" else f"{REFRESH_KEY}_{stream}"


def refresh_state(db: Session, stream: str = "p24") -> dict | None:
    row = db.get(AppSetting, _refresh_key(stream))
    return row.value if row is not None and isinstance(row.value, dict) else None


def _set_refresh(db: Session, state: dict, stream: str = "p24") -> dict:
    row = db.get(AppSetting, _refresh_key(stream))
    if row is None:
        db.add(AppSetting(key=_refresh_key(stream), value=state))
    else:
        row.value = state
    db.commit()
    return state


def begin_refresh(db: Session, date_from, date_to, mode: str, stream: str = "p24", org_ids: set[str] | None = None,
                  org_names: list[str] | None = None) -> dict:
    """Mark a refresh as running (one at a time per stream). Raises RefreshBusy while another one runs.
    org_ids: only these organizations (None: all of them)."""
    cur = refresh_state(db, stream)
    if cur and cur.get("status") == "running":
        started = datetime.fromisoformat(cur["started_at"])
        if _now() - started < REFRESH_STUCK:
            raise RefreshBusy("A refresh is already running. Its drafts appear under Being written as they start.")
    return _set_refresh(db, {
        "status": "running", "step": "scan", "mode": mode, "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(), "started_at": _now().isoformat(), "finished_at": None, "stats": {}, "error": None,
        "stream": stream, "org_ids": sorted(org_ids) if org_ids is not None else None, "org_names": org_names or [],
    }, stream)


def _in_days(item: DeskItem, start: datetime, end: datetime) -> bool:
    """Published on those days. Undated items don't count: an old page found today would look like today's
    news (they stay on the Daily desk under "Not written", with a Write draft button)."""
    return item.published_at is not None and start <= as_utc(item.published_at) < end


KEPT_STORY = ("approved", "published", "rejected")


def wipe_days(db: Session, date_from, date_to, stream: str = "p24", social_from=None, org_ids: set[str] | None = None) -> dict:
    """Full refresh, first step, done at once so the Review queue clears: delete the chosen days' news and the
    drafts written from it that are still in review. The refresh then reads everything again.

    Deleted: drafts in review written on those days from website news or social posts (the page lists drafts by
    the day they were written), and the desk items published on those days or behind those drafts. LinkedIn and
    Facebook posts are deleted only from `social_from` on (the days they are read again); with None they stay.
    Kept: approved, published and rejected stories and their news, dismissed items, items being written right
    now, and drafts not made from news (transcripts, recordings, Scoop Radar). org_ids: only those organizations'
    news and drafts (None: all). Returns counts."""
    from sqlalchemy.orm import selectinload

    from app.services import social_posts

    start, end = day_bounds(date_from)[0], day_bounds(date_to)[1]
    social_start = day_bounds(social_from)[0] if social_from else None
    items = list(db.scalars(select(DeskItem).where(DeskItem.stream == stream)))
    if org_ids is not None:
        items = [d for d in items if d.org_id in org_ids]
    by_url = {d.url: d for d in items}
    linked = {d.article_id for d in items if d.article_id}
    drafts = db.scalars(
        select(GeneratedArticle).options(selectinload(GeneratedArticle.sources)).where(
            GeneratedArticle.stream == stream, GeneratedArticle.status == "draft",
            GeneratedArticle.created_at >= start, GeneratedArticle.created_at < end)
    ).all()
    # Only drafts made from the desk's news: linked to an item, or written from an item's page or post.
    drop = {a.id: a for a in drafts if a.id in linked or any(s.url in by_url for s in a.sources)}
    behind = {s.url for a in drop.values() for s in a.sources}

    def kept_story(d: DeskItem) -> bool:
        art = db.get(GeneratedArticle, d.article_id) if d.article_id else None
        return art is not None and art.status in KEPT_STORY

    def can_go(d: DeskItem) -> bool:
        if d.status in ("writing", "dismissed") or kept_story(d):
            return False
        if d.channel in social_posts.PLATFORMS:  # only when it is read again
            return social_start is not None and d.published_at is not None and social_start <= as_utc(d.published_at) < end
        return True

    gone: set[int] = set()
    reset: list[DeskItem] = []
    for d in items:
        if not (_in_days(d, start, end) or d.article_id in drop or d.url in behind):
            continue
        if d.status in ("duplicate", "writing", "dismissed"):
            continue  # a duplicate is decided with the item it was merged into, below
        art = db.get(GeneratedArticle, d.article_id) if d.article_id else None
        if art is not None and art.status == "draft" and _in_days(d, start, end):
            drop[art.id] = art  # the day's news written later: its draft goes too (written again)
        if can_go(d):
            gone.add(d.id)
        elif d.article_id in drop or (art is None and d.status == "drafted"):
            reset.append(d)  # a post that isn't read again: written again from what the desk has
    for d in items:
        if d.status != "duplicate" or not (_in_days(d, start, end) or d.url in behind or (d.extra or {}).get("merged_into") in gone):
            continue
        target = (d.extra or {}).get("merged_into")
        if target is not None and target not in gone:
            continue  # merged into a story that stays: stays with it
        if can_go(d):
            gone.add(d.id)
        else:  # the item it joined is gone, but it can't be read again: a story of its own
            d.extra = {k: v for k, v in (d.extra or {}).items() if k != "merged_into"} or None
            d.status = "older"
    for d in reset:
        d.article_id, d.status, d.error = None, "older", None
    for d in items:
        if d.id in gone:
            db.delete(d)
        elif d.article_id in drop:
            d.article_id = None
    for a in drop.values():
        db.delete(a)
    db.commit()
    return {"removed": len(drop), "cleared": len(gone)}


def run_refresh(db: Session, date_from, date_to, mode: str, base_url: str | None = None, stream: str = "p24",
                reread_social: bool = False) -> dict:
    """Read the list again, then write drafts for the chosen days' news.

    mode "new": only news on those days without a draft yet.
    mode "full": wipe_days already deleted those days' news and drafts still in review; everything is read and
    written again (approved, published and rejected stories are kept). reread_social: the LinkedIn/Facebook
    posts were deleted too and social_posts.begin was called for them: read them again after the websites."""
    from app.services import draft_jobs, scan_store, social_posts

    state = refresh_state(db, stream) or {}
    org_ids = set(state["org_ids"]) if state.get("org_ids") is not None else None
    try:
        errors: list = []
        if stream == "medtech":
            from app.services import medtech_news

            scan = medtech_news.step_scan(db, errors, org_ids)
        else:
            scan = step_scan_general(db, errors, org_ids) if stream == "general" else step_scan(db, errors, org_ids)
        pre = state.get("stats") or {}
        state = _set_refresh(db, {**state, "step": "write", "stats": {**pre, "found": scan.get("found", 0), "new": scan.get("new", 0)}}, stream)
        if reread_social:
            state = _set_refresh(db, {**state, "step": "social"}, stream)
            social = social_posts.run(db, base_url, stream)  # stores the posts and starts their drafts
            extra = {"posts": (social.get("stats") or {}).get("posts", 0)} if social.get("status") == "done" else {"social_error": social.get("error")}
            state = _set_refresh(db, {**state, "step": "write", "stats": {**state["stats"], **extra}}, stream)
        start, end = day_bounds(date_from)[0], day_bounds(date_to)[1]
        rows = [d for d in db.scalars(select(DeskItem).where(
                    DeskItem.stream == stream, DeskItem.status.notin_(("dismissed", "duplicate", "writing"))))
                if _in_days(d, start, end) and (org_ids is None or d.org_id in org_ids)]
        removed = kept = 0
        todo: list[DeskItem] = []
        for d in rows:
            art = db.get(GeneratedArticle, d.article_id) if d.article_id else None
            if art is None:
                art = scan_store.existing_draft(db, [d.url])  # written earlier from a scan pick
            if art is not None and mode == "full" and art.status == "draft":
                db.delete(art)
                removed += 1
                d.article_id, d.status = None, "older"
                art = None
            if art is not None:
                d.status, d.article_id = "drafted", art.id
                kept += 1
                continue
            if d.status in WRITABLE or d.status == "drafted":
                todo.append(d)
        db.commit()
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        todo.sort(key=lambda d: as_utc(d.published_at or oldest), reverse=True)
        if stream == "medtech":
            todo = medtech_news.keep_news(db, todo)
        started = 0
        cap = MAX_GENERAL_REFRESH_DRAFTS if stream == "general" else MAX_REFRESH_DRAFTS
        if stream == "general":
            from app.services import general_news

            state = _set_refresh(db, {**state, "step": "check"}, stream)
            todo, chosen = general_news.choose(db, todo, start, end, cap, org_ids)
            state = _set_refresh(db, {**state, "step": "write", "stats": {**state["stats"], **chosen}}, stream)
        for d in todo[:cap]:
            d.status, d.error = "writing", None
            db.commit()
            draft_jobs.create(db, {"desk_item_id": d.id, "items": [{"title": d.title, "url": d.url}], "base_url": base_url}, title=d.title)
            started += 1
        removed += state["stats"].get("removed", 0)
        if not auto_news_enabled(db):
            park_queued(db, stream)  # found by this scan but not in the chosen days: listed, not waiting for a run
        stats = {**state["stats"], "in_days": len(rows), "removed": removed, "kept": kept, "writing": started,
                 "left": max(0, len(todo) - started), "feed_errors": len(errors), "orgs": scan.get("orgs", 0)}
        return _set_refresh(db, {**state, "status": "done", "step": None, "finished_at": _now().isoformat(), "stats": stats}, stream)
    except Exception as e:  # noqa: BLE001 - reported on the page
        log.exception("Refresh failed")
        db.rollback()
        social = social_posts.state(db, stream) if reread_social else None
        if social and social.get("status") == "running":  # it never got to read them: don't leave it spinning
            social_posts._set(db, {**social, "status": "failed", "step": None, "finished_at": _now().isoformat(),
                                   "error": "The full refresh stopped before reading the posts. Press Get social posts."})
        return _set_refresh(db, {**state, "status": "failed", "step": None, "finished_at": _now().isoformat(),
                                 "error": friendly_error(e)}, stream)
