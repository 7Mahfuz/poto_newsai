from __future__ import annotations

import calendar
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import parse_qs, urljoin, urlparse

import feedparser

from app.services.fetch.http import is_public_http_url

_TAG = re.compile(r"<[^>]+>")
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_ATTR_SRC = re.compile(r"""\bsrc\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.I)
_ATTR_DIM = re.compile(r"""\b(?:width|height)\s*=\s*(?:"(\d+)"|'(\d+)'|(\d+))""", re.I)
_PIXEL_HOSTS = ("pixel.wp.com", "stats.wordpress.com", "sb.scorecardresearch.com")
_SKIP_FILENAMES = ("/mytube/play.png",)


@dataclass
class FeedItem:
    url: str
    title: str
    summary: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    extra: dict = field(default_factory=dict)


def unwrap_redirect(link: str) -> str:
    """News aggregators (Bing News RSS) wrap each article in a click-tracking redirect. Return the
    publisher's own URL so extraction reads the real page and duplicates are detected across sources."""
    p = urlparse(link)
    if (p.hostname or "").lower().endswith("bing.com") and p.path.lower().startswith("/news/apiclick"):
        target = (parse_qs(p.query).get("url") or [""])[0]
        if is_public_http_url(target):
            return target
    return link


def strip_html(text: str | None) -> str | None:
    if not text:
        return None
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", text))).strip() or None


def normalize_image_url(raw: str | None, base_url: str | None = None) -> str | None:
    """Unescape HTML entities, resolve relative paths, and drop tracking pixels/invalid URLs."""
    if not raw:
        return None
    cleaned = html.unescape(raw).strip()
    if not cleaned or cleaned.startswith("data:"):
        return None
    if base_url:
        cleaned = urljoin(base_url, cleaned)
    if not is_public_http_url(cleaned):
        return None
    parsed = urlparse(cleaned)
    if (parsed.hostname or "").lower() in _PIXEL_HOSTS:
        return None
    if any(parsed.path.lower().endswith(s) for s in _SKIP_FILENAMES):
        return None
    return cleaned


def _is_tiny_img(tag: str) -> bool:
    for m in _ATTR_DIM.finditer(tag):
        val = int(next(g for g in m.groups() if g is not None))
        if val <= 2:
            return True
    return False


def extract_html_image(raw_html: str | None, base_url: str | None = None) -> str | None:
    """Return the first usable non-pixel <img src=...> URL from an HTML snippet."""
    if not raw_html:
        return None
    for m in _IMG_TAG.finditer(raw_html):
        tag = m.group(0)
        if _is_tiny_img(tag):
            continue
        src_m = _ATTR_SRC.search(tag)
        if not src_m:
            continue
        url = normalize_image_url(src_m.group(1) or src_m.group(2), base_url)
        if url:
            return url
    return None


def _entry_image(entry, base_url: str | None = None) -> str | None:
    item_base = entry.get("link") or base_url
    for key in ("media_content", "media_thumbnail"):
        for m in entry.get(key) or []:
            url = normalize_image_url(m.get("url"), item_base)
            if url:
                return url
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image"):
            url = normalize_image_url(link.get("href"), item_base)
            if url:
                return url
    blobs = [entry.get("summary") or ""]
    blobs.extend(c.get("value") or "" for c in (entry.get("content") or []) if isinstance(c, dict))
    for blob in blobs:
        url = extract_html_image(blob, item_base)
        if url:
            return url
    return None


def _entry_date(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def is_wordpress_feed(content: bytes) -> bool:
    head = content[:4000].lower()
    return b"wordpress.org" in head or b"wp-content" in head


def parse_feed(content: bytes | str, limit: int = 20, base_url: str | None = None) -> tuple[str | None, list[FeedItem]]:
    """Parse RSS/Atom bytes. Returns (feed title, items)."""
    parsed = feedparser.parse(content)
    items: list[FeedItem] = []
    for entry in parsed.entries[:limit]:
        link = unwrap_redirect((entry.get("link") or "").strip())
        title = strip_html(entry.get("title"))
        if not link or not title or not is_public_http_url(link):
            continue  # javascript:, data:, relative or empty links can't be fetched or linked safely
        summary_html = entry.get("summary") or next(
            (c.get("value") for c in (entry.get("content") or []) if isinstance(c, dict) and c.get("value")),
            None,
        )
        items.append(
            FeedItem(
                url=link,
                title=title,
                summary=strip_html(summary_html),
                author=entry.get("author"),
                published_at=_entry_date(entry),
                image_url=_entry_image(entry, base_url=base_url),
            )
        )
    return parsed.feed.get("title"), items


def looks_like_feed(content: bytes) -> bool:
    head = content[:2000].lower()
    return b"<rss" in head or b"<feed" in head or b"<rdf:rdf" in head
