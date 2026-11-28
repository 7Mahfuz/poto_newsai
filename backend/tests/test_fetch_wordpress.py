"""WordPress fetching: filters kept, conditional requests, no wasted requests, auto-detected sites keep working."""

from __future__ import annotations

import httpx
import pytest

from app.services.sources import fetch_source

POSTS = [
    {
        "link": "https://wp.example.org/2026/11/a/",
        "date_gmt": "2026-11-26T09:00:00",
        "title": {"rendered": "Post A"},
        "excerpt": {"rendered": "<p>Excerpt</p>"},
        "_embedded": {"wp:featuredmedia": [{"source_url": "https://wp.example.org/uploads/a.jpg"}]},
    }
]
WP_RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>WP</title>
<generator>https://wordpress.org/?v=6.8</generator>
<item><title>Post A</title><link>https://wp.example.org/2026/11/a/</link><description>No image.</description></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def _allow_all(monkeypatch):
    monkeypatch.setattr("app.services.fetch.http.check_url_allowed", lambda _u: None)
    monkeypatch.setattr("app.services.fetch.http.allowed", lambda _u, _h: True)


def _client(handler, log: list[httpx.Request]):
    def wrapped(request: httpx.Request) -> httpx.Response:
        log.append(request)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(wrapped))


def _wp_json(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=POSTS, headers={"content-type": "application/json", "etag": '"v1"'})


def test_wordpress_source_keeps_category_filter_and_explicit_per_page():
    log: list[httpx.Request] = []
    with _client(_wp_json, log) as http:
        res = fetch_source(type="wordpress", url="https://wp.example.org/wp-json/wp/v2/posts?categories=4&per_page=3", limit=10, http=http)
    params = dict(log[0].url.params)
    assert params["categories"] == "4" and params["per_page"] == "3" and params["_embed"] == "1"
    assert res.items[0].image_url == "https://wp.example.org/uploads/a.jpg"
    assert res.etag == '"v1"'


def test_wordpress_source_sends_conditional_headers_and_handles_304():
    log: list[httpx.Request] = []

    def handler(request):
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return _wp_json(request)

    with _client(handler, log) as http:
        res = fetch_source(type="wordpress", url="https://wp.example.org/", limit=5, etag='"v1"', http=http)
    assert res.method == "not-modified" and res.items == [] and res.etag == '"v1"'


def test_rss_enrichment_skips_posts_already_stored():
    log: list[httpx.Request] = []

    def handler(request):
        return httpx.Response(200, content=WP_RSS, headers={"content-type": "application/rss+xml"}) if request.url.path == "/feed/" else _wp_json(request)

    with _client(handler, log) as http:
        res = fetch_source(
            type="rss", url="https://wp.example.org/feed/", limit=5, http=http,
            known_urls=lambda urls: set(urls),  # every post is already in the database
        )
    assert [r.url.path for r in log] == ["/feed/"]  # no wp-json request
    assert res.items[0].image_url is None

    log.clear()
    with _client(handler, log) as http:
        res = fetch_source(type="rss", url="https://wp.example.org/feed/", limit=5, http=http, known_urls=lambda urls: set())
    assert "/wp-json/wp/v2/posts" in [r.url.path for r in log]
    assert res.items[0].image_url == "https://wp.example.org/uploads/a.jpg"


def test_website_detected_as_wordpress_keeps_working_on_the_next_run():
    """Auto-detect stores the wp-json endpoint as feed_url; the next run must read it as JSON, not RSS."""
    log: list[httpx.Request] = []

    def handler(request):
        if request.url.path == "/wp-json/wp/v2/posts":
            return _wp_json(request)
        if request.url.path == "/":
            return httpx.Response(200, text='<html><link rel="https://api.w.org/" href="/wp-json/"><body>Hi</body></html>',
                                  headers={"content-type": "text/html"})
        return httpx.Response(404)

    with _client(handler, log) as http:
        first = fetch_source(type="website", url="https://wp.example.org/", limit=5, http=http)
        assert first.method == "wordpress" and first.feed_url == "https://wp.example.org/wp-json/wp/v2/posts"
        second = fetch_source(type="website", url="https://wp.example.org/", limit=5, feed_url=first.feed_url, http=http)
    assert second.method == "wordpress" and second.items[0].title == "Post A"


def test_non_wordpress_website_is_not_probed_for_wp_json():
    log: list[httpx.Request] = []

    def handler(request):
        if request.url.path == "/":
            html = '<html><body><a href="https://site.example.org/2026/11/26/a-long-story-about-the-council-vote">' \
                   'A long story about the council vote today</a></body></html>'
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    with _client(handler, log) as http:
        res = fetch_source(type="website", url="https://site.example.org/", limit=5, http=http)
    assert res.method == "heuristic" and len(res.items) == 1
    assert not any("wp-json" in r.url.path for r in log)
