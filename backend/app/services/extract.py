"""Full-text extraction of a news article page (trafilatura)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
import trafilatura

from app.services import pubdate
from app.services.fetch.http import polite_get


@dataclass
class Extracted:
    text: str
    title: str | None
    author: str | None
    published_at: datetime | None
    image_url: str | None
    # Apply / register links and the article's own links: [{"url", "text", "kind"}] (services/links.py)
    links: list[dict] = field(default_factory=list)


def extract_html(html: str, url: str) -> Extracted | None:
    doc = trafilatura.bare_extraction(
        html, url=url, with_metadata=True, include_comments=False, include_tables=False, favor_precision=True
    )
    if doc is None:
        return None
    data = doc if isinstance(doc, dict) else doc.as_dict()
    text = (data.get("text") or "").strip()
    if len(text) < 300:  # paywall stub, video page, etc.
        return None
    published = None
    if data.get("date"):
        try:
            raw = str(data["date"]).strip()
            published = datetime.fromisoformat(raw)
            if len(raw) <= 10:  # a date with no time: midnight Eastern, shown as a date
                published = pubdate.date_only(published.date())
            elif published.tzinfo is None:  # naive values are taken as UTC; real offsets are converted
                published = published.replace(tzinfo=timezone.utc)
            else:
                published = published.astimezone(timezone.utc)
        except ValueError:
            published = None
    # No date in the page metadata, or no time of day: read the one the page prints in its text.
    published = pubdate.better(published, pubdate.from_text(text))
    return Extracted(
        text=text,
        title=data.get("title"),
        author=data.get("author"),
        published_at=published,
        image_url=data.get("image"),
        links=_links(html, url),
    )


def _links(html: str, url: str) -> list[dict]:
    from app.services.links import page_links

    try:
        return page_links(html, url)
    except Exception:  # noqa: BLE001 - the links are extra: never lose the article over them
        return []


def fetch_and_extract(url: str, http: httpx.Client) -> Extracted | None:
    r = polite_get(http, url)
    r.raise_for_status()
    return extract_html(r.text, str(r.url))


def content_hash(text: str) -> str:
    normalized = re.sub(r"\W+", " ", text.lower()).strip()
    return hashlib.sha256(normalized[:5000].encode()).hexdigest()
