"""Daily desk: what was found on the Potomac24 list today (or on an earlier day), by section. Also the
Automatic news switch and the organizations an editor can choose to read."""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.transcripts import _public_base
from app.auth import require_user
from app.config import get_settings
from app.db import get_db
from app.models import DeskItem, GeneratedArticle, PipelineRun, as_utc
from app.schemas import DraftJobOut
from app.services import daily_desk, draft_jobs, general_news, image_edit, p24_categories, social_posts, story_type

router = APIRouter(prefix="/api/desk", tags=["desk"], dependencies=[Depends(require_user)])

HISTORY_DAYS = 14


def _iso(dt: datetime | None) -> str | None:
    return as_utc(dt).isoformat() if dt else None


def _article(a: GeneratedArticle | None) -> dict | None:
    if a is None:
        return None
    cands = a.image_candidates or []
    return {
        "id": a.id,
        "headline": a.headline,
        "dek": a.dek,
        "status": a.status,
        "image_url": a.image_url,
        "image_credit": a.image_credit,
        "p24_categories": a.p24_categories or [],
        "has_source_image": any(c.get("provider") == "source" for c in cands),
        "has_ai_image": any(c.get("ai_generated") or c.get("ai_edited") for c in cands),
        "created_at": _iso(a.created_at),
    }


def _item(d: DeskItem, a: GeneratedArticle | None) -> dict:
    return {
        "id": d.id,
        "url": d.url,
        "title": d.title,
        "summary": d.summary,
        "org_name": d.org_name,
        "channel": d.channel,
        "section": d.section,
        "stream": d.stream or "p24",
        "region": d.region,
        # General News: how it fits the client's brief ({"fit", "topic", "score", "why"}), once judged
        "brief_check": (d.extra or {}).get(general_news.CHECK_KEY),
        # The badge: the draft's type once written, else the section's (or Pitch competition by its words).
        "story_type": a.story_type if a is not None else story_type.from_section(d.section, d.title, d.summary),
        "status": d.status,
        "error": d.error,
        "attempts": d.attempts,
        "image_url": d.image_url,
        "published_at": _iso(d.published_at),
        "event_start": _iso(d.event_start),
        "found_at": _iso(d.found_at),
        "article": _article(a),
        # The website page behind this story (badge "Website"), or None when it's known only from social media.
        "website_url": social_posts.website_url(d, a.sources if a is not None else None),
        # The LinkedIn/Facebook posts behind this item: its own post, and posts merged into it (the same story).
        "social_posts": social_posts.post_links(
            ([d.url] if d.channel in social_posts.PLATFORMS else [])
            + [n.get("url") for n in (d.extra or {}).get("social_posts") or [] if n.get("url")]
        ),
    }


Stream = Literal["p24", "general", "medtech"]


@router.get("")
def desk(day: date | None = None, stream: Stream = "p24", db: Session = Depends(get_db)):
    """One day's items (Eastern time; today by default), with the last two weeks' counts for the day picker.
    stream: p24 (Potomac24 Daily Desk) or general (General Daily Desk: regional news websites)."""
    s = get_settings()
    general, medtech = stream == "general", stream == "medtech"
    auto_on = daily_desk.auto_news_enabled(db)
    today = daily_desk.eastern_day(daily_desk._now())
    day = day or today
    start, end = daily_desk.day_bounds(day)
    rows = list(db.scalars(select(DeskItem).where(DeskItem.stream == stream, DeskItem.found_at >= start, DeskItem.found_at < end)))
    ids = [d.article_id for d in rows if d.article_id]
    arts = {a.id: a for a in db.scalars(select(GeneratedArticle).where(GeneratedArticle.id.in_(ids)))} if ids else {}

    since, _ = daily_desk.day_bounds(today - timedelta(days=HISTORY_DAYS - 1))
    history: dict[date, dict] = {}
    for found_at, status in db.execute(
        select(DeskItem.found_at, DeskItem.status).where(DeskItem.stream == stream, DeskItem.found_at >= since)
    ):
        h = history.setdefault(daily_desk.eastern_day(found_at), {"total": 0, "drafted": 0})
        if status not in ("duplicate", "dismissed"):
            h["total"] += 1
        if status == "drafted":
            h["drafted"] += 1

    last = db.scalar(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1))
    rows.sort(key=lambda d: as_utc(d.published_at or d.event_start or d.found_at), reverse=True)
    return {
        "day": day.isoformat(),
        "today": today.isoformat(),
        "days": [
            {"day": d.isoformat(), **history.get(d, {"total": 0, "drafted": 0})}
            for d in (today - timedelta(days=n) for n in range(HISTORY_DAYS))
        ],
        "items": [_item(d, arts.get(d.article_id)) for d in rows],
        "last_run": None if last is None else {
            "id": last.id, "status": last.status, "current_step": last.current_step,
            "started_at": _iso(last.started_at), "finished_at": _iso(last.finished_at),
            "stats": {k: last.stats.get(k) for k in ("scan", "write", "cards", "general_scan", "general_write", "medtech_scan", "medtech_write")
                      if (last.stats or {}).get(k)},
        },
        "stream": stream,
        "auto": {
            "max_per_run": s.general_max_drafts_per_run if general else s.medtech_max_drafts_per_run if medtech else s.desk_max_drafts_per_run,
            "lookback_hours": s.general_lookback_hours if general else s.medtech_lookback_hours if medtech else s.desk_lookback_hours,
            "cron_minute": s.pipeline_cron_minute,
            "ai_images": image_edit.available(),
            "orgs": len(general_news.outlets()) if general else len(daily_desk.org_choices(db, stream)) if medtech else len(daily_desk.main_list(db)),
            "enabled": s.general_news_enabled if general else True,
            # False: news is read and written only when an editor presses Refresh news / Get news
            "hourly": auto_on and ((s.general_news_enabled and s.general_auto) if general else s.medtech_auto if medtech else True),
            "auto_news": auto_on,
        },
        # General News: the outlets read, by state (DC / MD / VA / PA)
        "regions": [
            {"key": k, "name": n, "outlets": [o["name"] for o in general_news.outlets() if o["region"] == k]}
            for k, n in general_news.REGIONS.items()
        ] if general else [],
    }


class ItemPatch(BaseModel):
    section: Literal["news", "events", "funding"] | None = None
    # dismiss: hide an item nobody will write; restore: bring a dismissed one back (as not written yet)
    action: Literal["dismiss", "restore"] | None = None


def _get(db: Session, item_id: int) -> DeskItem:
    d = db.get(DeskItem, item_id)
    if d is None:
        raise HTTPException(404, "That item is no longer on the desk. Refresh the page.")
    return d


@router.patch("/items/{item_id}")
def update_item(item_id: int, body: ItemPatch, db: Session = Depends(get_db)):
    d = _get(db, item_id)
    if body.section:
        d.section = body.section
    if body.action == "dismiss":
        if d.status in ("writing",):
            raise HTTPException(409, "A draft is being written for this item right now. Wait for it to finish.")
        d.status = "dismissed"
    elif body.action == "restore" and d.status == "dismissed":
        d.status = "drafted" if d.article_id else "older"
    db.commit()
    a = db.get(GeneratedArticle, d.article_id) if d.article_id else None
    return _item(d, a)


@router.post("/items/{item_id}/write", response_model=DraftJobOut, status_code=202)
def write_item(item_id: int, request: Request, db: Session = Depends(get_db)):
    """Write a draft for an item now (an older one, or one that was skipped or failed). Runs in the background."""
    d = _get(db, item_id)
    if d.status == "writing":
        raise HTTPException(409, "A draft is already being written for this item.")
    if d.article_id and db.get(GeneratedArticle, d.article_id):
        raise HTTPException(409, "This item already has a draft. Open it from the desk.")
    d.status, d.error = "writing", None
    db.commit()
    job = draft_jobs.create(
        db,
        {"desk_item_id": d.id, "items": [{"title": d.title, "url": d.url}], "base_url": _public_base(request)},
        title=d.title,
    )
    from app.api.stories import _job_out

    return _job_out(job)


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    """potomac24.com's categories (live from the site, else the last list read, else the built-in snapshot)."""
    cats, origin = p24_categories.load(db)
    return {"categories": cats, "origin": origin}


class DeskSettings(BaseModel):
    free_sources: bool | None = None
    # Automatic news: the hourly run, the GitHub / external cron and Scoop Radar's checks. Off by default.
    auto_news: bool | None = None


def _desk_settings(db: Session) -> dict:
    return {"free_sources": daily_desk.free_sources_enabled(db), "auto_news": daily_desk.auto_news_enabled(db)}


@router.get("/settings")
def get_desk_settings(db: Session = Depends(get_db)):
    return _desk_settings(db)


@router.put("/settings")
def put_desk_settings(body: DeskSettings, db: Session = Depends(get_db)):
    if body.free_sources is not None:
        daily_desk.set_free_sources(db, body.free_sources)
    if body.auto_news is not None:
        daily_desk.set_auto_news(db, body.auto_news)
    return _desk_settings(db)


@router.get("/orgs")
def org_choices(stream: Stream = "p24", db: Session = Depends(get_db)):
    """The organizations an editor can choose to read news from (Refresh news / Get news / Get social posts)."""
    return {"stream": stream, "orgs": daily_desk.org_choices(db, stream)}


@router.get("/orgs/drafts")
def org_drafts(stream: Stream = "p24", db: Session = Depends(get_db)):
    """The organization cards on the review page: each one's drafts waiting in review, whatever day they were written."""
    return daily_desk.org_drafts(db, stream)


def _chosen(db: Session, stream: str, org_ids: list[str] | None) -> tuple[set[str] | None, list[str]]:
    try:
        return daily_desk.chosen_orgs(db, stream, org_ids)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class RefreshIn(BaseModel):
    date_from: date
    date_to: date
    # new: only news without a draft yet; full: also rewrite the days' drafts still waiting for review
    mode: Literal["new", "full"] = "new"
    stream: Stream = "p24"  # general: the General News websites; medtech: the Maryland MedTech list
    # Only these organizations (ids from GET /api/desk/orgs). Empty or missing: all of them.
    org_ids: list[str] | None = None
    # Potomac24, "Just new ones": also read the organizations' LinkedIn and Facebook posts in the same press (new
    # posts only; Apify credit). A full refresh always reads them again.
    social: bool = False


def _refresh_thread(date_from: date, date_to: date, mode: str, base_url: str, stream: str = "p24",
                    reread_social: bool = False) -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        daily_desk.run_refresh(db, date_from, date_to, mode, base_url, stream=stream, reread_social=reread_social)


def _social_days(db: Session, date_from: date, date_to: date, org_ids: set[str] | None = None,
                 org_names: list[str] | None = None, stream: str = "p24") -> tuple[date | None, str | None]:
    """Full refresh of Potomac24: the first day whose LinkedIn/Facebook posts are deleted and read again (at most
    the last MAX_SOCIAL_DAYS of the range, Apify cost), or None and why they are kept."""
    first = max(date_from, date_to - timedelta(days=social_posts.MAX_SOCIAL_DAYS - 1))
    try:
        social_posts.begin(db, social_posts.PLATFORMS, first, date_to, org_ids, org_names, stream)
    except social_posts.SocialError as e:  # not set up, no pages, or already running (SocialBusy)
        return None, str(e)
    return first, None


@router.post("/refresh", status_code=202)
def start_refresh(body: RefreshIn, request: Request, db: Session = Depends(get_db)):
    """Read the Potomac24 list again and write drafts for the chosen days (Eastern time). Runs in the background:
    GET /api/desk/refresh shows its progress; the drafts show under Being written."""
    date_from, date_to = sorted((body.date_from, body.date_to))
    today = daily_desk.eastern_day(daily_desk._now())
    if date_from > today:
        raise HTTPException(422, "Those days haven't happened yet. Pick today or earlier.")
    if (date_to - date_from).days > 31:
        raise HTTPException(422, "Refresh at most a month at a time.")
    date_to = min(date_to, today)
    org_ids, org_names = _chosen(db, body.stream, body.org_ids)
    if body.stream == "general":
        from app.services import general_brief

        if general_brief.running(db):
            raise HTTPException(409, "The Regional brief is reading the same websites right now. Try again when it's ready.")
    try:
        state = daily_desk.begin_refresh(db, date_from, date_to, body.mode, body.stream, org_ids, org_names)
    except daily_desk.RefreshBusy as e:
        raise HTTPException(409, str(e)) from e
    social_from = None
    if body.mode == "new" and body.social and body.stream != "general":
        # The website and web news first, then the posts of the same organizations, in one press.
        social_from, why = _social_days(db, date_from, date_to, org_ids, org_names, body.stream)
        state = daily_desk._set_refresh(db, {**state, "stats": {"social_kept": why} if why else {"social_from": social_from.isoformat()}},
                                        body.stream)
    if body.mode == "full":
        # Cleared now, so the page empties at once; the websites (and posts) are read again in the background.
        stats: dict = {}
        if body.stream != "general":
            social_from, why = _social_days(db, date_from, date_to, org_ids, org_names, body.stream)
            if why:
                stats["social_kept"] = why
            else:
                stats["social_from"] = social_from.isoformat()
        try:
            stats |= daily_desk.wipe_days(db, date_from, date_to, body.stream, social_from, org_ids)
        except Exception as e:
            db.rollback()
            daily_desk._set_refresh(db, {**state, "status": "failed", "step": None, "finished_at": daily_desk._now().isoformat(),
                                         "error": daily_desk.friendly_error(e)}, body.stream)
            if social_from:
                social_posts._set(db, {**(social_posts.state(db, body.stream) or {"stream": body.stream}), "status": "failed", "step": None,
                                       "finished_at": daily_desk._now().isoformat(), "error": "The full refresh couldn't clear the days."})
            raise HTTPException(500, f"Couldn't clear those days: {daily_desk.friendly_error(e)}") from e
        state = daily_desk._set_refresh(db, {**state, "stats": stats}, body.stream)
    threading.Thread(
        target=_refresh_thread,
        args=(date_from, date_to, body.mode, _public_base(request), body.stream, social_from is not None),
        daemon=True,
    ).start()
    return state


@router.get("/refresh")
def refresh_status(stream: Stream = "p24", db: Session = Depends(get_db)):
    """The last refresh of that stream (null if none ran)."""
    return daily_desk.refresh_state(db, stream)


def _social_thread(base_url: str, stream: str = "p24") -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        social_posts.run(db, base_url, stream)


@router.get("/social")
def social_status(stream: Stream = "p24", db: Session = Depends(get_db)):
    """Whether "Get social posts" can run, how many pages it reads, and the last run (null if none)."""
    return {
        "configured": social_posts.configured(),
        "pages": {p: len(v) for p, v in social_posts.pages(db, stream=stream).items()},
        "last": social_posts.state(db, stream),
    }


class SocialIn(BaseModel):
    stream: Literal["p24", "medtech"] = "p24"
    platforms: list[Literal["linkedin", "facebook"]] = ["linkedin", "facebook"]
    date_from: date | None = None  # Eastern days to read; today when not given
    date_to: date | None = None
    org_ids: list[str] | None = None  # only these organizations' pages; empty or missing: all of them


@router.post("/social", status_code=202)
def start_social(request: Request, body: SocialIn | None = None, db: Session = Depends(get_db)):
    """Read the chosen days' (default today) LinkedIn and Facebook posts from the list (Apify), then write drafts
    for the new ones. Runs in the background: GET /api/desk/social shows its progress; the drafts show under Being
    written."""
    body = body or SocialIn()
    org_ids, org_names = _chosen(db, body.stream, body.org_ids)
    try:
        state = social_posts.begin(db, body.platforms, body.date_from, body.date_to, org_ids, org_names, body.stream)
    except social_posts.SocialBusy as e:
        raise HTTPException(409, str(e)) from e
    except social_posts.SocialError as e:
        raise HTTPException(422, str(e)) from e
    threading.Thread(target=_social_thread, args=(_public_base(request), body.stream), daemon=True).start()
    return state
