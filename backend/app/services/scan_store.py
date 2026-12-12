"""Saved news scans and "already written" marks.

A scan reads dozens of feeds (30-60 seconds). Its result is kept in the database, one per list, so opening the
page again shows the saved headlines at once: the feeds are read again only when the editor presses Fetch.

Every headline that already has a draft is marked with that draft, so nobody pays the AI to write it twice.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting, DraftJob, GeneratedArticle, GeneratedArticleSource, RawArticle

KEY_PREFIX = "scan:"
ACTIVE = ("queued", "running", "waiting")  # "waiting": rate-limited, starts again by itself


def save(db: Session, name: str, result: dict) -> None:
    """Keep `result` (already JSON-ready) as the saved scan for `name`."""
    key = KEY_PREFIX + name
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=result))
    else:
        row.value = result
    db.commit()


def load(db: Session, name: str) -> dict | None:
    row = db.get(AppSetting, KEY_PREFIX + name)
    return row.value if row is not None and isinstance(row.value, dict) else None


def drafts_for(db: Session, urls: list[str]) -> dict[str, GeneratedArticle]:
    """The newest draft written from each URL (any status), keyed by URL."""
    found: dict[str, GeneratedArticle] = {}
    urls = list(dict.fromkeys(u for u in urls if u))
    for n in range(0, len(urls), 400):
        rows = db.execute(
            select(RawArticle.url, GeneratedArticle)
            .join(GeneratedArticleSource, GeneratedArticleSource.raw_article_id == RawArticle.id)
            .join(GeneratedArticle, GeneratedArticle.id == GeneratedArticleSource.generated_article_id)
            .where(RawArticle.url.in_(urls[n : n + 400]))
            .order_by(GeneratedArticle.created_at)
        )
        for url, art in rows:
            found[url] = art  # ordered oldest first: the newest wins
    return found


def mark_written(db: Session, result: dict) -> dict:
    """Add `article_id` / `article_status` to every scan item that already has a draft."""
    items = list(result.get("items") or []) + list(result.get("events") or [])
    drafts = drafts_for(db, [i.get("url") for i in items])
    for i in items:
        art = drafts.get(i.get("url"))
        i["article_id"] = art.id if art else None
        i["article_status"] = art.status if art else None
    return result


def existing_draft(db: Session, urls: list[str]) -> GeneratedArticle | None:
    """The newest draft already written from all of `urls` (the same pick written before), or None."""
    urls = list(dict.fromkeys(u for u in urls if u))
    if not urls:
        return None
    want = set(urls)
    rows = db.scalars(
        select(GeneratedArticle)
        .join(GeneratedArticleSource, GeneratedArticleSource.generated_article_id == GeneratedArticle.id)
        .join(RawArticle, RawArticle.id == GeneratedArticleSource.raw_article_id)
        .where(RawArticle.url == urls[0])
        .order_by(GeneratedArticle.created_at.desc())
    )
    for art in rows:
        if {r.url for r in art.sources} >= want:
            return art
    return None


def writing_now(db: Session, urls: list[str]) -> DraftJob | None:
    """A draft job still writing exactly this pick (pressed twice, or from two tabs)."""
    want = set(urls)
    for job in db.scalars(select(DraftJob).where(DraftJob.status.in_(ACTIVE))):
        if {i.get("url") for i in (job.request or {}).get("items") or []} == want:
            return job
    return None
