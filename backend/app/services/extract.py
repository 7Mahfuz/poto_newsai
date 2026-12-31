"""Full-text extraction of a news article page (trafilatura)."""

from __future__ import annotations

import hashlib
import io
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
    # The photos inside the article: [{"url", "alt"}] (services/source_photos.py)
    images: list[dict] = field(default_factory=list)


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
        images=_images(html, url),
    )


def _images(html: str, url: str) -> list[dict]:
    from app.services.source_photos import on_page

    try:
        return on_page(html, url)
    except Exception:  # noqa: BLE001 - the photos are extra: never lose the article over them
        return []


def _links(html: str, url: str) -> list[dict]:
    from app.services.links import page_links

    try:
        return page_links(html, url)
    except Exception:  # noqa: BLE001 - the links are extra: never lose the article over them
        return []


MAX_PDF_BYTES = 25 * 1024 * 1024
PAGE_MARK = "[Page 1]"  # how a PDF's text starts (documents._pdf): marks a report / document source


def is_document(text: str | None) -> bool:
    """A source read from a PDF (a report, a study, a guide): its text starts with the first page's marker."""
    return (text or "").lstrip().startswith(PAGE_MARK)


def looks_like_pdf(content: bytes, content_type: str | None = None) -> bool:
    return "application/pdf" in (content_type or "").lower() or content[:5] == b"%PDF-"


def extract_pdf(data: bytes, url: str) -> Extracted | None:
    """A PDF (an impact report, a study, a guide) as a source: its text page by page ("[Page 1] ..."), its own
    title (or the file name), and the day it was made as the publish date. None when it has no readable text."""
    from urllib.parse import unquote, urlparse

    from pypdf import PdfReader

    from app.services.documents import DocumentError, _pdf

    if len(data) > MAX_PDF_BYTES:
        return None
    try:
        doc = _pdf(data)
    except DocumentError:
        return None
    text = doc.text.strip()
    if len(text) < 300:
        return None
    title = author = published = None
    try:
        meta = PdfReader(io.BytesIO(data)).metadata
        if meta is not None:
            title, author = (meta.title or "").strip() or None, (meta.author or "").strip() or None
            made = meta.creation_date or meta.modification_date
            published = pubdate.date_only(made.date()) if made else None
    except Exception:  # noqa: BLE001 - the details are extras: the text is what counts
        pass
    if not title or len(title) < 6 or title.lower().endswith((".doc", ".docx", ".pdf", ".indd")):
        name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
        title = re.sub(r"\.pdf$", "", name, flags=re.I).replace("_", " ").replace("-", " ").strip() or None
    return Extracted(text=text, title=title, author=author, published_at=published, image_url=None, links=[])


def extract_response(content: bytes, content_type: str | None, url: str, encoding: str | None = None) -> Extracted | None:
    """A downloaded page or file (read directly or through Apify) as a source: a PDF or a web page."""
    if looks_like_pdf(content, content_type):
        return extract_pdf(content, url)
    return extract_html(content.decode(encoding or "utf-8", errors="replace"), url)


def fetch_and_extract(url: str, http: httpx.Client, apify: bool = False) -> Extracted | None:
    """apify=True: a page the site refuses to the app is read through Apify instead (polite_get)."""
    r = polite_get(http, url, apify=apify)
    r.raise_for_status()
    if looks_like_pdf(r.content, r.headers.get("content-type")):
        return extract_pdf(r.content, str(r.url))
    return extract_html(r.text, str(r.url))


def content_hash(text: str) -> str:
    normalized = re.sub(r"\W+", " ", text.lower()).strip()
    return hashlib.sha256(normalized[:5000].encode()).hexdigest()
