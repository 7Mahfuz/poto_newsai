"""Fetch the latest items for one source (used by the pipeline and the admin "Test source" preview)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.services.fetch import website
from app.services.fetch.http import client, polite_get
from app.services.fetch.rss import FeedItem, looks_like_feed, parse_feed


@dataclass
class FetchResult:
    items: list[FeedItem]
    method: str  # rss | discovered-rss | sitemap | selector | heuristic | not-modified
    feed_url: str | None = None
    feed_title: str | None = None
    etag: str | None = None
    last_modified: str | None = None


def _read_feed(http: httpx.Client, feed_url: str, limit: int, etag: str | None, last_modified: str | None):
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    r = polite_get(http, feed_url, headers=headers)
    if r.status_code == 304:
        return None, [], r
    r.raise_for_status()
    if not looks_like_feed(r.content):
        raise ValueError("URL did not return an RSS/Atom feed")
    title, items = parse_feed(r.content, limit)
    return title, items, r


def fetch_source(
    *,
    type: str,
    url: str,
    limit: int,
    feed_url: str | None = None,
    selectors: dict | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
    http: httpx.Client | None = None,
) -> FetchResult:
    own = http is None
    http = http or client()
    try:
        if type == "rss":
            title, items, r = _read_feed(http, url, limit, etag, last_modified)
            if r.status_code == 304:
                return FetchResult([], "not-modified", url, etag=etag, last_modified=last_modified)
            return FetchResult(items, "rss", url, title, r.headers.get("etag"), r.headers.get("last-modified"))

        if type == "sitemap":
            return FetchResult(website.from_news_sitemap(url, http, limit), "sitemap")

        # type == "website"
        selector = (selectors or {}).get("link")
        if selector:
            return FetchResult(website.from_listing_page(url, http, limit, selector), "selector")
        resolved = feed_url or website.discover_feed(url, http)
        if resolved:
            title, items, r = _read_feed(http, resolved, limit, etag, last_modified)
            if r.status_code == 304:
                return FetchResult([], "not-modified", resolved, etag=etag, last_modified=last_modified)
            if items:
                return FetchResult(
                    items, "discovered-rss", resolved, title, r.headers.get("etag"), r.headers.get("last-modified")
                )
        items = website.from_news_sitemap(url, http, limit)
        if items:
            return FetchResult(items, "sitemap")
        return FetchResult(website.from_listing_page(url, http, limit), "heuristic")
    finally:
        if own:
            http.close()
