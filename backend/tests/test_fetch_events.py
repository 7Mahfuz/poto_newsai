import json
from datetime import date

import httpx

from app.services.fetch.events import parse_events
from app.services.fetch.rss import parse_feed, unwrap_redirect
from app.services.fetch.website import from_sitemap_url


def _page(*blocks) -> str:
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(b)}</script>' for b in blocks)
    return f"<html><head>{scripts}</head><body></body></html>"


def _event(name, url, start, region="MD", **extra):
    return {
        "@type": "Event",
        "name": name,
        "url": url,
        "startDate": start,
        "description": "Meet founders.",
        "image": "https://img.example.com/e.jpg",
        "location": {"@type": "Place", "name": "Hall", "address": {"addressLocality": "Baltimore", "addressRegion": region}},
        **extra,
    }


def test_parse_events_reads_itemlist_and_filters_region_and_past():
    html = _page(
        {
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "item": _event("Pitch night", "https://ev.example.com/1", "2026-12-02T18:30:00")},
                {"@type": "ListItem", "item": _event("Texas mixer", "https://ev.example.com/2", "2026-12-02", region="TX")},
                {"@type": "ListItem", "item": _event("Old expo", "https://ev.example.com/3", "2026-01-01")},
            ],
        },
        {"@graph": [_event("DC summit", "https://ev.example.com/4", "2026-12-10", region="District of Columbia")]},
        {"@type": "Organization", "name": "not an event"},
    )
    items = parse_events(html, today=date(2026, 11, 27))
    assert [i.title for i in items] == ["Pitch night", "DC summit"]
    first = items[0]
    assert first.summary.startswith("When: Wednesday, December 2, 2026 at 6:30 PM. Where: Hall, Baltimore, MD.")
    assert first.summary.endswith("Meet founders.")
    assert first.image_url == "https://img.example.com/e.jpg"
    assert items[1].extra["event_region"] == "DC"


def test_parse_events_without_region_filter_and_bad_json():
    html = '<script type="application/ld+json">{not json</script>' + _page(_event("Texas mixer", "https://ev.example.com/2", "2026-12-02", region="TX"))
    assert [i.title for i in parse_events(html, regions=None, today=date(2026, 11, 27))] == ["Texas mixer"]


def test_unwrap_bing_redirect():
    wrapped = "http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=x&url=https%3a%2f%2fwww.citybiz.co%2farticle%2f1&c=1"
    assert unwrap_redirect(wrapped) == "https://www.citybiz.co/article/1"
    assert unwrap_redirect("https://www.bing.com/news/apiclick.aspx?url=javascript:alert(1)").startswith("https://www.bing.com/")
    assert unwrap_redirect("https://example.com/a") == "https://example.com/a"
    rss = f"""<rss version="2.0"><channel><title>Bing</title><item><title>TEDCO invests</title>
    <link>{wrapped.replace("&", "&amp;")}</link></item></channel></rss>"""
    _, items = parse_feed(rss)
    assert items[0].url == "https://www.citybiz.co/article/1"


def test_sitemap_url_filters_path_and_reads_page_titles(monkeypatch):
    monkeypatch.setattr("app.services.fetch.http.check_url_allowed", lambda _u: None)
    monkeypatch.setattr("app.services.fetch.http.allowed", lambda _u, _h: True)
    monkeypatch.setattr("app.services.fetch.http.PER_DOMAIN_DELAY", 0)
    sitemap = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://org.example.com/page/about</loc></url>
      <url><loc>https://org.example.com/events/100</loc></url>
      <url><loc>https://org.example.com/events/200</loc></url>
    </urlset>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            return httpx.Response(200, content=sitemap, headers={"content-type": "application/xml"})
        n = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, text=f'<html><head><meta property="og:title" content="Event {n}">'
                                        f'<meta property="og:description" content="About {n}"></head></html>')

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        items = from_sitemap_url("https://org.example.com/sitemap.xml", http, limit=5, path_filter="/events/")
    # Newest first (sitemaps append new pages), and only /events/ pages.
    assert [(i.url, i.title, i.summary) for i in items] == [
        ("https://org.example.com/events/200", "Event 200", "About 200"),
        ("https://org.example.com/events/100", "Event 100", "About 100"),
    ]
