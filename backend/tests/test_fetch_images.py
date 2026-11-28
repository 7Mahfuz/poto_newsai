"""Tests for RSS image parsing improvements, news sitemap images, and WordPress wp-json support."""

from __future__ import annotations

import httpx

from app.services.fetch.rss import is_wordpress_feed, parse_feed
from app.services.fetch.website import from_news_sitemap
from app.services.fetch.wordpress import parse_wp_posts, wp_posts_endpoint
from app.services.sources import fetch_source


def test_rss_extracts_content_encoded_single_quotes_unescape_and_skips_pixels():
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <channel>
        <title>WP News</title>
        <generator>https://wordpress.org/?v=7.1.5</generator>
        <item>
          <title>Story with content:encoded image</title>
          <link>https://example.org/2026/11/story-one</link>
          <description>Short summary without image.</description>
          <content:encoded><![CDATA[
            <img src="https://pixel.wp.com/b.gif?v=1" width="1" height="1" />
            <img src='/uploads/hero.jpg?w=800&#038;q=90' width='800' height='450' />
          ]]></content:encoded>
        </item>
      </channel>
    </rss>"""

    assert is_wordpress_feed(rss)
    _, items = parse_feed(rss)
    assert len(items) == 1
    assert items[0].image_url == "https://example.org/uploads/hero.jpg?w=800&q=90"


def test_wp_posts_endpoint_and_parse_wp_posts():
    assert wp_posts_endpoint("https://creativecommons.org/feed/") == "https://creativecommons.org/wp-json/wp/v2/posts"
    assert wp_posts_endpoint("https://blogs.loc.gov/loc/feed/atom/") == "https://blogs.loc.gov/loc/wp-json/wp/v2/posts"
    assert (
        wp_posts_endpoint("https://example.org/wp-json/wp/v2/posts?categories=4")
        == "https://example.org/wp-json/wp/v2/posts?categories=4"  # filters survive
    )

    posts = [
        {
            "link": "https://example.org/post-1",
            "date_gmt": "2026-11-26T12:00:00",
            "title": {"rendered": "First &amp; Best Post"},
            "excerpt": {"rendered": "<p>Summary text.</p>"},
            "content": {"rendered": "<p>Body</p>"},
            "_embedded": {
                "author": [{"name": "Jane Doe"}],
                "wp:featuredmedia": [{"source_url": "https://example.org/wp-content/uploads/feat.jpg"}],
            },
        },
        {
            "link": "https://example.org/post-2",
            "date_gmt": "2026-11-25T10:00:00",
            "title": {"rendered": "Fallback Content Image"},
            "excerpt": {"rendered": ""},
            "content": {"rendered": '<p>Text</p><img src="/img/inline.png" width="600" height="400" />'},
            "_embedded": {},
        },
    ]

    items = parse_wp_posts(posts)
    assert len(items) == 2
    assert items[0].title == "First & Best Post"
    assert items[0].author == "Jane Doe"
    assert items[0].image_url == "https://example.org/wp-content/uploads/feat.jpg"
    assert items[1].image_url == "https://example.org/img/inline.png"


def test_fetch_source_enriches_wordpress_rss_from_wp_json(monkeypatch):
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <title>CC Blog</title>
      <generator>https://wordpress.org/?v=6.8</generator>
      <item>
        <title>Open Culture Update</title>
        <link>https://wp.example.org/2026/11/open-culture/</link>
        <description>No image in RSS summary.</description>
      </item>
    </channel></rss>"""

    wp_json = [
        {
            "link": "https://wp.example.org/2026/11/open-culture/",
            "date_gmt": "2026-11-26T09:00:00",
            "title": {"rendered": "Open Culture Update"},
            "excerpt": {"rendered": "<p>Excerpt</p>"},
            "_embedded": {"wp:featuredmedia": [{"source_url": "https://wp.example.org/uploads/cover.jpg"}]},
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/feed/":
            return httpx.Response(200, content=rss_xml, headers={"content-type": "application/rss+xml"})
        if request.url.path == "/wp-json/wp/v2/posts":
            return httpx.Response(200, json=wp_json, headers={"content-type": "application/json"})
        return httpx.Response(404)

    monkeypatch.setattr("app.services.fetch.http.check_url_allowed", lambda _u: None)
    monkeypatch.setattr("app.services.fetch.http.allowed", lambda _u, _h: True)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        res = fetch_source(type="rss", url="https://wp.example.org/feed/", limit=5, http=http)
        assert res.method == "rss"
        assert len(res.items) == 1
        assert res.items[0].image_url == "https://wp.example.org/uploads/cover.jpg"

        wp_res = fetch_source(type="wordpress", url="https://wp.example.org/", limit=5, http=http)
        assert wp_res.method == "wordpress"
        assert wp_res.items[0].image_url == "https://wp.example.org/uploads/cover.jpg"


def test_news_sitemap_extracts_image_loc(monkeypatch):
    sitemap_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
            xmlns:news="http://www.google.com/schemas/sitemap-news/0.9"
            xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
      <url>
        <loc>https://site.example.org/2026/11/story</loc>
        <news:news><news:title>Breaking Story</news:title></news:news>
        <image:image><image:loc>https://site.example.org/photo.jpg</image:loc></image:image>
      </url>
    </urlset>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/news-sitemap.xml":
            return httpx.Response(200, content=sitemap_xml, headers={"content-type": "application/xml"})
        return httpx.Response(404)

    monkeypatch.setattr("app.services.fetch.http.check_url_allowed", lambda _u: None)
    monkeypatch.setattr("app.services.fetch.http.allowed", lambda _u, _h: True)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        items = from_news_sitemap("https://site.example.org/", http, 5)
        assert len(items) == 1
        assert items[0].image_url == "https://site.example.org/photo.jpg"
