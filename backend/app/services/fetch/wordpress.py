"""Fetch posts and featured images via WordPress REST API (/wp-json/wp/v2/posts?_embed=1)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from app.services.fetch.http import Blocked, is_public_http_url, polite_get
from app.services.fetch.rss import FeedItem, extract_html_image, normalize_image_url, strip_html

log = logging.getLogger(__name__)
_FEED_SUFFIX = re.compile(r"/(?:feed(?:/atom|/rss|/rdf)?|rss(?:\.xml)?|atom\.xml|index\.xml)/?$", re.I)


def is_wp_endpoint(url: str | None) -> bool:
    return bool(url) and "/wp-json/" in (urlparse(url).path or "")


def wp_posts_endpoint(url: str) -> str:
    """Resolve a site, feed, or wp-json URL to its WordPress v2 posts endpoint.

    A wp-json URL keeps its query string, so filters such as ?categories=4 still apply."""
    p = urlparse(url.strip())
    path = p.path or ""
    if "/wp-json/" in path:
        return urlunparse((p.scheme, p.netloc, path.rstrip("/"), "", p.query, ""))
    base_path = _FEED_SUFFIX.sub("", path).rstrip("/")
    return urlunparse((p.scheme, p.netloc, f"{base_path}/wp-json/wp/v2/posts", "", "", ""))


def _wp_root_endpoint(url: str) -> str:
    p = urlparse(url.strip())
    return urlunparse((p.scheme, p.netloc, "/wp-json/wp/v2/posts", "", "", ""))


def _parse_wp_date(post: dict) -> datetime | None:
    for key, assumed_utc in (("date_gmt", True), ("date", False)):
        raw = post.get(key)
        if not raw or not isinstance(raw, str):
            continue
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc) if assumed_utc else dt.astimezone(timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _featured_image(post: dict, post_url: str) -> str | None:
    embedded = post.get("_embedded") or {}
    for media in embedded.get("wp:featuredmedia") or []:
        if not isinstance(media, dict):
            continue
        url = normalize_image_url(media.get("source_url"), post_url)
        if url:
            return url
        sizes = ((media.get("media_details") or {}).get("sizes") or {})
        for size_key in ("large", "medium_large", "full", "medium"):
            url = normalize_image_url((sizes.get(size_key) or {}).get("source_url"), post_url)
            if url:
                return url
    rendered_content = (post.get("content") or {}).get("rendered")
    return extract_html_image(rendered_content, post_url)


def _author_name(post: dict) -> str | None:
    for author in (post.get("_embedded") or {}).get("author") or []:
        if isinstance(author, dict) and author.get("name"):
            return str(author["name"]).strip() or None
    return None


def parse_wp_posts(posts: list[dict], limit: int = 20) -> list[FeedItem]:
    items: list[FeedItem] = []
    for post in posts[:limit]:
        if not isinstance(post, dict):
            continue
        link = (post.get("link") or "").strip()
        title = strip_html((post.get("title") or {}).get("rendered"))
        if not link or not title or not is_public_http_url(link):
            continue
        excerpt = (post.get("excerpt") or {}).get("rendered") or (post.get("content") or {}).get("rendered")
        items.append(
            FeedItem(
                url=link,
                title=title,
                summary=strip_html(excerpt),
                author=_author_name(post),
                published_at=_parse_wp_date(post),
                image_url=_featured_image(post, link),
            )
        )
    return items


def _with_params(endpoint: str, limit: int) -> str:
    """Add per_page and _embed, keeping any filters already in the URL (an explicit per_page wins)."""
    p = urlparse(endpoint)
    params = dict(parse_qsl(p.query, keep_blank_values=True))
    params.setdefault("per_page", str(min(max(limit, 1), 50)))
    params["_embed"] = "1"
    return urlunparse(p._replace(query=urlencode(params)))


def _get_wp_json(endpoint: str, http: httpx.Client, limit: int, headers: dict | None = None) -> httpx.Response:
    r = polite_get(http, _with_params(endpoint, limit), headers=headers or {})
    if r.status_code == 304:
        return r
    r.raise_for_status()
    if "json" not in (r.headers.get("content-type") or "").lower():
        raise ValueError("WordPress endpoint did not return JSON")
    if not isinstance(r.json(), list):
        raise ValueError("WordPress endpoint did not return a post list")
    return r


@dataclass
class WPFetch:
    items: list[FeedItem]
    endpoint: str
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None


def read_wp(
    url: str, http: httpx.Client, limit: int = 20, etag: str | None = None, last_modified: str | None = None
) -> WPFetch:
    """Fetch posts + featured images from a WordPress site's REST API.

    Sends If-None-Match / If-Modified-Since when we have them, so a site (or its cache) that supports
    conditional requests answers 304 instead of resending every post with embedded media each run."""
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    endpoint = wp_posts_endpoint(url)
    try:
        r = _get_wp_json(endpoint, http, limit, headers)
    except httpx.HTTPStatusError as e:
        root_ep = _wp_root_endpoint(url)
        if e.response.status_code != 404 or root_ep == endpoint:
            raise
        endpoint = root_ep
        r = _get_wp_json(endpoint, http, limit, headers)
    if r.status_code == 304:
        return WPFetch([], endpoint, not_modified=True, etag=etag, last_modified=last_modified)
    return WPFetch(
        parse_wp_posts(r.json(), limit=limit),
        endpoint,
        etag=r.headers.get("etag"),
        last_modified=r.headers.get("last-modified"),
    )


def from_wp_api(url: str, http: httpx.Client, limit: int = 20) -> list[FeedItem]:
    """Fetch articles + featured images from a WordPress site's REST API."""
    return read_wp(url, http, limit).items


def _norm_link(url: str) -> str:
    p = urlparse(url.strip())
    return f"{p.netloc.lower()}{p.path.rstrip('/')}"


def enrich_missing_images(feed_url: str, items: list[FeedItem], http: httpx.Client) -> list[FeedItem]:
    """Fill missing image_url values on WordPress RSS items using wp:featuredmedia.

    Callers pass only items worth enriching (new ones): this costs one extra, fairly heavy request."""
    if not any(i.image_url is None for i in items):
        return items
    try:
        wp_items = from_wp_api(feed_url, http, limit=max(len(items), 15))
    except (httpx.HTTPError, Blocked, ValueError) as e:
        log.debug("WordPress image enrichment skipped for %s: %s", feed_url, e)
        return items
    by_link = {_norm_link(w.url): w.image_url for w in wp_items if w.image_url}
    for item in items:
        if item.image_url is None:
            item.image_url = by_link.get(_norm_link(item.url))
    return items
