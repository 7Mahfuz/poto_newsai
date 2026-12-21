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
from app.services.fetch.rss import FeedItem, looks_like_feed, normalize_image_url

COMMON_FEED_PATHS = ["/feed", "/rss", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml", "/feeds/all.rss"]
SITEMAP_PATHS = ["/news-sitemap.xml", "/sitemap_news.xml", "/sitemap-news.xml"]
# URLs that look like articles: contain a date, or a long hyphenated slug
ARTICLE_HINT = re.compile(r"/20\d\d/|/\d{4}-\d{2}-\d{2}|/[a-z0-9]+(?:-[a-z0-9]+){4,}")
SKIP_HINT = re.compile(r"/(tag|tags|category|author|video|videos|live|podcast|newsletter|about|contact)/", re.I)


_WP_MARKERS = (b"/wp-content/", b"/wp-includes/", b"api.w.org")


def discover_feed(url: str, http: httpx.Client, hints: dict | None = None) -> str | None:
    """Find the site's RSS/Atom feed. Fills hints["wordpress"] when the homepage shows WordPress."""
    try:
        r = polite_get(http, url)
        r.raise_for_status()
    except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
        # One clear failure instead of N more slow attempts against a site that is refusing us.
        raise Blocked(f"{BOT_BLOCK_HINT} ({type(e).__name__})") from e
    if looks_like_feed(r.content):
        return str(r.url)
    if hints is not None:
        # WordPress sends a Link: <.../wp-json/>; rel="https://api.w.org/" header on every page.
        hints["wordpress"] = "api.w.org" in r.headers.get("link", "") or any(m in r.content for m in _WP_MARKERS)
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
                img_loc = u.find("image:loc")
                img_url = normalize_image_url(img_loc.text.strip(), loc.text.strip()) if img_loc else None
                items.append(FeedItem(url=loc.text.strip(), title=title.text.strip(), image_url=img_url))
        if items:
            return items
    return []


def _page_title(url: str, http: httpx.Client) -> tuple[str | None, str | None, str | None]:
    """(title, description, image) from a page's Open Graph tags, falling back to <title>."""
    r = polite_get(http, url)
    if r.status_code != 200:
        return None, None, None
    soup = BeautifulSoup(r.text, "lxml")

    def meta(prop: str) -> str | None:
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        return (tag.get("content") or "").strip() or None if tag else None

    title = meta("og:title") or (soup.title.get_text(strip=True) if soup.title else None)
    image = meta("og:image")
    return title, meta("og:description") or meta("description"), normalize_image_url(image, url) if image else None


def from_sitemap_url(url: str, http: httpx.Client, limit: int, path_filter: str | None = None) -> list[FeedItem]:
    """Newest pages listed in a regular sitemap (or sitemap index), optionally only paths containing
    `path_filter` (e.g. "/events/"). For sites whose own pages are JavaScript-only or have no feed."""
    r = polite_get(http, url)
    r.raise_for_status()
    soup = BeautifulSoup(r.content, "xml")
    if soup.find("sitemapindex"):
        children = [s.find("loc").text.strip() for s in soup.find_all("sitemap") if s.find("loc")]
        if path_filter:
            hint = path_filter.strip("/").split("/")[0]
            children = [c for c in children if hint in c] or children
        items: list[FeedItem] = []
        for child in children[-3:]:  # the last child sitemaps usually hold the newest pages
            items += from_sitemap_url(child, http, limit - len(items), path_filter)
            if len(items) >= limit:
                break
        return items[:limit]

    entries = []
    for pos, u in enumerate(soup.find_all("url")):
        loc = u.find("loc")
        link = loc.text.strip() if loc else ""
        if not is_public_http_url(link) or (path_filter and path_filter not in urlparse(link).path):
            continue
        lastmod = u.find("lastmod")
        entries.append((lastmod.text.strip() if lastmod else "", pos, u, link))
    # Newest first: by lastmod when present, otherwise by position (sitemaps usually append new pages).
    entries.sort(key=lambda e: (e[0], e[1]), reverse=True)
    items = []
    for _, _, u, link in entries[: limit * 2]:
        title_tag = u.find("news:title") or u.find("title")
        title, summary, image = (title_tag.text.strip(), None, None) if title_tag else (None, None, None)
        if not title:
            try:
                title, summary, image = _page_title(link, http)
            except (httpx.HTTPError, Blocked):
                continue
        if title:
            items.append(FeedItem(url=link, title=title[:300], summary=summary, image_url=image))
        if len(items) >= limit:
            break
    return items


def from_listing_page(
    url: str, http: httpx.Client, limit: int, selector: str | None = None, apify: bool = False
) -> list[FeedItem]:
    """Article links on a news listing page. apify=True: a site that refuses the app is read through Apify."""
    r = polite_get(http, url, apify=apify)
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
