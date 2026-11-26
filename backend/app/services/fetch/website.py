"""Turn a plain website into a list of article links.

Order of attempts: <link rel="alternate"> RSS/Atom -> common feed paths -> news sitemap ->
CSS selector (admin-provided) -> heuristic link harvesting from the homepage.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.services.fetch.http import BOT_BLOCK_HINT, Blocked, is_public_http_url, polite_get
from app.services.fetch.rss import FeedItem, looks_like_feed

COMMON_FEED_PATHS = ["/feed", "/rss", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml", "/feeds/all.rss"]
SITEMAP_PATHS = ["/news-sitemap.xml", "/sitemap_news.xml", "/sitemap-news.xml"]
# URLs that look like articles: contain a date, or a long hyphenated slug
ARTICLE_HINT = re.compile(r"/20\d\d/|/\d{4}-\d{2}-\d{2}|/[a-z0-9]+(?:-[a-z0-9]+){4,}")
SKIP_HINT = re.compile(r"/(tag|tags|category|author|video|videos|live|podcast|newsletter|about|contact)/", re.I)


def discover_feed(url: str, http: httpx.Client) -> str | None:
    try:
        r = polite_get(http, url)
        r.raise_for_status()
    except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
        # One clear failure instead of N more slow attempts against a site that is refusing us.
        raise Blocked(f"{BOT_BLOCK_HINT} ({type(e).__name__})") from e
    if looks_like_feed(r.content):
        return str(r.url)
    soup = BeautifulSoup(r.text, "lxml")
    for link in soup.find_all("link", rel=lambda v: v and "alternate" in v):
        t = (link.get("type") or "").lower()
        if ("rss" in t or "atom" in t) and link.get("href"):
            return urljoin(str(r.url), link["href"])
    base = f"{urlparse(str(r.url)).scheme}://{urlparse(str(r.url)).netloc}"
    for path in COMMON_FEED_PATHS:
        try:
            fr = polite_get(http, base + path)
            if fr.status_code == 200 and looks_like_feed(fr.content):
                return str(fr.url)
        except httpx.TimeoutException:
            return None
        except (httpx.HTTPError, Blocked):
            continue
    return None


def from_news_sitemap(url: str, http: httpx.Client, limit: int) -> list[FeedItem]:
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    for path in SITEMAP_PATHS:
        try:
            r = polite_get(http, base + path)
        except httpx.TimeoutException:
            return []
        except (httpx.HTTPError, Blocked):
            continue
        if r.status_code != 200 or b"<urlset" not in r.content[:3000]:
            continue
        soup = BeautifulSoup(r.content, "xml")
        items = []
        for u in soup.find_all("url")[:limit]:
            loc = u.find("loc")
            title = u.find("news:title") or u.find("title")
            if loc and title and is_public_http_url(loc.text.strip()):
                items.append(FeedItem(url=loc.text.strip(), title=title.text.strip()))
        if items:
            return items
    return []


def from_listing_page(url: str, http: httpx.Client, limit: int, selector: str | None = None) -> list[FeedItem]:
    r = polite_get(http, url)
    soup = BeautifulSoup(r.text, "lxml")
    host = urlparse(str(r.url)).netloc
    anchors = soup.select(selector) if selector else soup.find_all("a", href=True)
    seen: set[str] = set()
    items: list[FeedItem] = []
    for a in anchors:
        if a.name != "a":
            a = a.find("a", href=True) or a
        href = a.get("href")
        title = " ".join(a.get_text(" ", strip=True).split())
        if not href or len(title) < 25:
            continue
        full = urljoin(str(r.url), href).split("#")[0]
        if urlparse(full).netloc != host or full in seen:
            continue
        if not selector and (not ARTICLE_HINT.search(full) or SKIP_HINT.search(full)):
            continue
        seen.add(full)
        items.append(FeedItem(url=full, title=title[:300]))
        if len(items) >= limit:
            break
    return items
