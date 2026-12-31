"""Turn articles an editor picked from a scan (by URL) into stored raw articles a draft can be written from.

Picked articles are kept with status "picked": the pipeline neither re-extracts nor clusters them, so
writing one story by hand never makes the automatic run draft a second story from the same articles.
Articles from outlets that aren't saved sources hang off a hidden holder source per outlet (type
"manual", inactive), so drafts still credit the real outlet by name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import RawArticle, Source
from app.services.extract import Extracted, content_hash, fetch_and_extract
from app.services.fetch.http import Blocked, client

PICKED_SOURCE_PREFIX = "internal://picked/"


@dataclass
class Pick:
    url: str
    title: str
    outlet: str
    feed_url: str | None = None
    category: str = "General"
    summary: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None


@dataclass
class Skipped:
    url: str
    title: str
    reason: str


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "outlet"


def _source_for(db: Session, pick: Pick) -> Source:
    if pick.feed_url:
        key = pick.feed_url.rstrip("/")
        saved = db.scalar(
            select(Source).where(
                Source.type != "manual",
                or_(Source.url.in_([key, key + "/"]), Source.feed_url.in_([key, key + "/"])),
            )
        )
        if saved:
            return saved
    url = PICKED_SOURCE_PREFIX + _slug(pick.outlet)
    holder = db.scalar(select(Source).where(Source.url == url))
    if holder is None:
        holder = Source(name=pick.outlet[:200], type="manual", url=url, active=False, category=pick.category)
        db.add(holder)
        db.flush()
    return holder


def _refused(e: Exception) -> bool:
    """The site turned the app away (a bot block, robots.txt, too many requests) or hung: worth asking Apify."""
    if isinstance(e, (Blocked, httpx.TimeoutException)):
        return True
    return isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403, 429, 451, 503)


def _keep(db: Session, pick: Pick, doc: Extracted, existing: RawArticle | None) -> RawArticle:
    if existing is not None:  # stored by the pipeline but not extracted yet
        existing.text = doc.text
        existing.content_hash = content_hash(doc.text)
        existing.status = "picked"
        existing.links = doc.links or None
        existing.images = doc.images
        return existing
    src = _source_for(db, pick)
    raw = RawArticle(
        source_id=src.id,
        url=pick.url,
        title=(pick.title or doc.title or urlparse(pick.url).netloc)[:800],
        author=(doc.author or None) and doc.author[:300],
        published_at=pick.published_at or doc.published_at,
        feed_summary=pick.summary,
        text=doc.text,
        image_url=pick.image_url or doc.image_url,
        content_hash=content_hash(doc.text),
        links=doc.links or None,
        images=doc.images,
        status="picked",
    )
    raw.source = src
    db.add(raw)
    return raw


def store_picks(db: Session, picks: list[Pick], via_apify: bool = False) -> tuple[list[RawArticle], list[Skipped]]:
    """Read each picked page (or PDF) in full and store it. Pages without readable article text are skipped.

    via_apify: pages whose site turns the app away (tedcomd.com's bot block, robots.txt) are then read through
    Apify instead, all in one run (fetch/apify_reader.py). Only where a page matters enough to wait a minute
    and pay a cent for it: the links a post shares, and pages an editor adds to a draft."""
    ready: list[RawArticle] = []
    skipped: list[Skipped] = []
    refused: list[tuple[Pick, RawArticle | None, str]] = []
    with client() as http:
        for pick in picks:
            existing = db.scalar(select(RawArticle).where(RawArticle.url == pick.url))
            if existing is not None and existing.text:
                ready.append(existing)
                continue
            try:
                doc = fetch_and_extract(pick.url, http)
            except Exception as e:  # noqa: BLE001
                reason = f"couldn't open the page ({type(e).__name__})"
                if via_apify and _refused(e):
                    refused.append((pick, existing, reason))
                else:
                    skipped.append(Skipped(pick.url, pick.title, reason))
                continue
            if doc is None:
                skipped.append(Skipped(pick.url, pick.title, "no readable article text (paywall, video, event or list page)"))
                continue
            ready.append(_keep(db, pick, doc, existing))
    if refused:
        from app.services.fetch import apify_reader

        read, error = apify_reader.read([p.url for p, _, _ in refused])
        for pick, existing, reason in refused:
            doc = read.get(pick.url)
            if doc is None:
                why = "the site blocks the app, and reading it through Apify didn't work either"
                skipped.append(Skipped(pick.url, pick.title, f"{reason}: {why}" + (f" ({error})" if error else "")))
                continue
            ready.append(_keep(db, pick, doc, existing))
    db.flush()
    return ready, skipped
