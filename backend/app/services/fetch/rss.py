from __future__ import annotations

import calendar
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import feedparser

from app.services.fetch.http import is_public_http_url

_TAG = re.compile(r"<[^>]+>")


@dataclass
class FeedItem:
    url: str
    title: str
    summary: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    extra: dict = field(default_factory=dict)


def strip_html(text: str | None) -> str | None:
    if not text:
        return None
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", text))).strip() or None


def _entry_image(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for m in entry.get(key) or []:
            if m.get("url"):
                return m["url"]
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image"):
            return link.get("href")
    m = re.search(r'<img[^>]+src="([^"]+)"', entry.get("summary", "") or "")
    return m.group(1) if m else None


def _entry_date(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def parse_feed(content: bytes | str, limit: int = 20) -> tuple[str | None, list[FeedItem]]:
    """Parse RSS/Atom bytes. Returns (feed title, items)."""
    parsed = feedparser.parse(content)
    items: list[FeedItem] = []
    for entry in parsed.entries[:limit]:
        link = (entry.get("link") or "").strip()
        title = strip_html(entry.get("title"))
        if not link or not title or not is_public_http_url(link):
            continue  # javascript:, data:, relative or empty links can't be fetched or linked safely
        items.append(
            FeedItem(
                url=link.strip(),
                title=title,
                summary=strip_html(entry.get("summary")),
                author=entry.get("author"),
                published_at=_entry_date(entry),
                image_url=_entry_image(entry),
            )
        )
    return parsed.feed.get("title"), items


def looks_like_feed(content: bytes) -> bool:
    head = content[:2000].lower()
    return b"<rss" in head or b"<feed" in head or b"<rdf:rdf" in head
