"""Fetch the latest items for one source (used by the pipeline and the admin "Test source" preview)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.services.fetch import calendar, events, newsletter, website, wordpress, youtube
from app.services.fetch.http import Blocked, client, polite_get
from app.services.fetch.rss import FeedItem, is_wordpress_feed, looks_like_feed, parse_feed


@dataclass
class FetchResult:
    items: list[FeedItem]
    method: str  # rss | youtube-api | discovered-rss | wordpress | sitemap | events | selector | heuristic | not-modified
    feed_url: str | None = None
    feed_title: str | None = None
    etag: str | None = None
    last_modified: str | None = None


# Given candidate article URLs, returns the ones already stored (so we don't spend requests on them).
KnownUrls = Callable[[list[str]], set[str]]


def _read_feed(
    http: httpx.Client,
    feed_url: str,
    limit: int,
    etag: str | None,
    last_modified: str | None,
    known_urls: KnownUrls | None = None,
):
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
    title, items = parse_feed(r.content, limit, base_url=str(r.url))
    if items and is_wordpress_feed(r.content):
        # Only new, image-less posts justify the extra wp-json request; known ones were saved already.
        known = known_urls([i.url for i in items]) if known_urls else set()
        fresh = [i for i in items if i.image_url is None and i.url not in known]
        if fresh:
            wordpress.enrich_missing_images(str(r.url), fresh, http)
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
    known_urls: KnownUrls | None = None,
    apify: bool = True,
) -> FetchResult:
    """apify (default on, owner 2026-12-22): a listing or events page that refuses the app is read through Apify
    (about a minute). Feeds, sitemaps and wp-json can't be: on a site that refuses the app its own page is the list."""
    own = http is None
    http = http or client()
    try:
        if type == "rss":
            title, items, r = _read_feed(http, url, limit, etag, last_modified, known_urls)
            if r.status_code == 304:
                return FetchResult([], "not-modified", url, etag=etag, last_modified=last_modified)
            return FetchResult(items, "rss", url, title, r.headers.get("etag"), r.headers.get("last-modified"))

        if type == "wordpress" or (type == "website" and wordpress.is_wp_endpoint(feed_url)):
            # A website auto-detected as WordPress stores its wp-json endpoint as feed_url: read it as JSON.
            wp = wordpress.read_wp(feed_url if type == "website" else url, http, limit, etag, last_modified)
            if wp.not_modified:
                return FetchResult([], "not-modified", wp.endpoint, etag=etag, last_modified=last_modified)
            return FetchResult(wp.items, "wordpress", wp.endpoint, etag=wp.etag, last_modified=wp.last_modified)

        if type == "sitemap":
            if urlparse(url).path.lower().endswith(".xml"):
                # A specific sitemap file: list its newest pages (optionally only one section, e.g. /events/).
                path = (selectors or {}).get("path")
                return FetchResult(website.from_sitemap_url(url, http, limit, path), "sitemap", url)
            return FetchResult(website.from_news_sitemap(url, http, limit), "sitemap")

        if type == "newsletter":
            # Emails from the organization's senders in the newsletter mailbox (selectors.from), not a web fetch.
            items = newsletter.latest(url, (selectors or {}).get("from"), limit)
            return FetchResult(items, "newsletter", url)

        if type == "calendar":
            # Upcoming events from an .ics feed. Optionally only those located in some states ("MD,DC").
            raw = (selectors or {}).get("regions")
            regions = {r.strip().upper() for r in raw.split(",") if r.strip()} if raw else None
            return FetchResult(calendar.from_calendar(url, http, limit, regions), "calendar", url)

        if type == "youtube":
            return FetchResult(youtube.latest(url, http, limit), "youtube-api", url)

        if type == "events":
            # Upcoming events from the page's schema.org JSON-LD, limited to Potomac24's region by default.
            raw = (selectors or {}).get("regions")
            regions = {r.strip().upper() for r in raw.split(",") if r.strip()} if raw else events.DEFAULT_REGIONS
            return FetchResult(events.from_event_page(url, http, limit, regions, apify=apify), "events", url)

        # type == "website"
        selector = (selectors or {}).get("link")
        if selector:
            return FetchResult(website.from_listing_page(url, http, limit, selector, apify=apify), "selector")
        hints: dict = {}
        try:
            resolved = feed_url or website.discover_feed(url, http, hints)
            if resolved:
                title, items, r = _read_feed(http, resolved, limit, etag, last_modified, known_urls)
                if r.status_code == 304:
                    return FetchResult([], "not-modified", resolved, etag=etag, last_modified=last_modified)
                if items:
                    return FetchResult(
                        items, "discovered-rss", resolved, title, r.headers.get("etag"), r.headers.get("last-modified")
                    )
        except Blocked:
            if not apify:
                raise
            # The site refuses the app: its feeds and sitemaps can't be read through Apify, its page can.
            return FetchResult(website.from_listing_page(url, http, limit, apify=True), "heuristic")
        items = website.from_news_sitemap(url, http, limit)
        if items:
            return FetchResult(items, "sitemap")
        if hints.get("wordpress"):  # only probe wp-json on sites whose homepage says they run WordPress
            try:
                wp = wordpress.read_wp(url, http, limit)
                if wp.items:
                    return FetchResult(wp.items, "wordpress", wp.endpoint, etag=wp.etag, last_modified=wp.last_modified)
            except (httpx.HTTPError, Blocked, ValueError):
                pass
        return FetchResult(website.from_listing_page(url, http, limit, apify=apify), "heuristic")
    finally:
        if own:
            http.close()
