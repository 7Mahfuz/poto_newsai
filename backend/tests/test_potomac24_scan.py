from datetime import datetime, timedelta, timezone

from app.services import potomac24_scan
from app.services.fetch.rss import FeedItem
from app.services.sources import FetchResult

NOW = datetime.now(timezone.utc)


def _fake_fetch(*, type, url, limit, selectors=None, **_):
    if "fails" in url:
        raise ValueError("boom")
    if type == "events":
        return FetchResult(
            [
                FeedItem(url="https://ev.test/soon", title="Soon", extra={"event_start": (NOW + timedelta(days=2)).isoformat()}),
                FeedItem(url="https://ev.test/later", title="Later", extra={"event_start": (NOW + timedelta(days=9)).isoformat()}),
                FeedItem(url="https://ev.test/past", title="Past", extra={"event_start": (NOW - timedelta(days=3)).isoformat()}),
            ],
            "events",
        )
    return FetchResult(
        [
            FeedItem(url="https://a.test/old", title="Old", published_at=NOW - timedelta(days=40)),
            FeedItem(url="https://a.test/new/", title="New", published_at=NOW - timedelta(hours=1)),
            FeedItem(url="https://a.test/undated", title="Undated"),
        ],
        "rss",
    )


ORGS = [
    {"id": "a", "name": "Org A", "feeds": [
        {"id": "a-0", "label": "Own news", "channel": "news", "type": "rss", "url": "https://a.test/feed"},
        {"id": "a-1", "label": "Mentions", "channel": "mentions", "type": "rss", "url": "https://a.test/dup-feed"},
    ]},
    {"id": "b", "name": "Org B", "feeds": [
        {"id": "b-0", "label": "Events", "channel": "events", "type": "events", "url": "https://ev.test/list"},
        {"id": "b-1", "label": "Broken", "channel": "news", "type": "rss", "url": "https://fails.test/feed"},
    ]},
]


def test_scan_orders_news_newest_first_and_splits_upcoming_events(monkeypatch):
    monkeypatch.setattr(potomac24_scan, "fetch_source", _fake_fetch)
    out = potomac24_scan.scan(ORGS)

    # Duplicates across feeds (trailing slash too) appear once; undated items sink to the bottom.
    assert [i["title"] for i in out["items"]] == ["New", "Past", "Old", "Undated"]
    assert [i["title"] for i in out["events"]] == ["Soon", "Later"]

    feeds = {f["feed_id"]: f for f in out["feeds"]}
    assert feeds["a-0"]["ok"] and feeds["a-0"]["count"] == 3
    assert not feeds["b-1"]["ok"] and "boom" in feeds["b-1"]["error"]


def test_scan_can_be_limited_to_some_organizations(monkeypatch):
    monkeypatch.setattr(potomac24_scan, "fetch_source", _fake_fetch)
    out = potomac24_scan.scan(ORGS, {"b"})
    assert {f["org_id"] for f in out["feeds"]} == {"b"}


def test_scan_endpoint_marks_added_feeds(api, db, monkeypatch):
    from app.models import Source

    monkeypatch.setattr(potomac24_scan, "fetch_source", _fake_fetch)
    db.add(Source(name="MTC", url="https://mdtechcouncil.com/feed/"))
    db.commit()

    r = api.post("/api/sources/potomac24/scan", json={"org_ids": ["md-tech-council"]})
    assert r.status_code == 200, r.text
    body = r.json()
    added = {f["feed_id"]: f["added"] for f in body["feeds"]}
    assert added["md-tech-council-news-0"] is True
    assert added["md-tech-council-mentions-1"] is False
    assert body["items"][0]["org_name"] == "Maryland Tech Council"


def test_read_reports_pages_without_article_text(api, monkeypatch):
    import app.api.sources as sources_api

    monkeypatch.setattr(sources_api, "fetch_and_extract", lambda url, http: None)
    r = api.post("/api/sources/read", json={"url": "https://a.test/page"})
    assert r.status_code == 200
    assert r.json()["ok"] is False and "readable" in r.json()["error"]


# ---- Writing a draft from picked scan items --------------------------------

def _fake_doc(url, http):
    from app.services.extract import Extracted

    if "paywall" in url:
        return None
    return Extracted(text=f"Full article text for {url}. " * 30, title="Page title", author="Reporter", published_at=None, image_url=None)


def test_compose_picked_stores_readable_articles_and_writes_one_draft(api, db, monkeypatch):
    import app.api.stories as stories_api
    import app.services.picked as picked
    from app.models import GeneratedArticle, RawArticle, Source

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)
    seen = {}

    def fake_generate(db_, sources, style_note=None):
        seen["sources"] = [(a.title, a.source.name, a.status) for a in sources]
        gen = GeneratedArticle(headline="Composed", slug="composed", body_md="Body")
        db_.add(gen)
        db_.commit()
        return gen

    monkeypatch.setattr(stories_api, "generate_from_sources", fake_generate)
    db.add(Source(name="Fishbowl", url="https://fishbowl.test/feed/"))
    db.commit()

    r = api.post("/api/stories/compose-picked", json={"items": [
        {"url": "https://fishbowl.test/a", "title": "A", "outlet": "Baltimore Fishbowl", "feed_url": "https://fishbowl.test/feed"},
        {"url": "https://bizjournals.test/b", "title": "B", "outlet": "bizjournals.test", "feed_url": "https://bing.test/rss"},
        {"url": "https://paper.test/paywall", "title": "C", "outlet": "Paper"},
    ]})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["used"] == 2 and body["headline"] == "Composed"
    assert [s["title"] for s in body["skipped"]] == ["C"]
    # A saved source is credited by its own name; an unknown outlet gets a hidden holder source.
    assert seen["sources"] == [("A", "Fishbowl", "picked"), ("B", "bizjournals.test", "picked")]
    assert db.query(RawArticle).count() == 2
    hidden = db.query(Source).filter(Source.type == "manual").one()
    assert hidden.active is False
    assert all(s["type"] != "manual" for s in api.get("/api/sources").json())


def test_compose_picked_with_nothing_readable_is_422_and_stores_nothing(api, db, monkeypatch):
    import app.services.picked as picked
    from app.models import RawArticle

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)
    r = api.post("/api/stories/compose-picked", json={"items": [{"url": "https://paper.test/paywall", "title": "C", "outlet": "Paper"}]})
    assert r.status_code == 422
    assert "could be read" in r.json()["detail"]
    assert db.query(RawArticle).count() == 0


def test_scan_saved_sources(api, db, monkeypatch):
    from app.models import Source

    monkeypatch.setattr(potomac24_scan, "fetch_source", _fake_fetch)
    db.add_all([Source(name="On", url="https://on.test/feed"), Source(name="Off", url="https://off.test/feed", active=False)])
    db.commit()
    r = api.post("/api/sources/scan", json={"scope": "saved"})
    assert r.status_code == 200, r.text
    assert [f["org_name"] for f in r.json()["feeds"]] == ["On"]
    assert r.json()["items"][0]["feed_url"] == "https://on.test/feed"
