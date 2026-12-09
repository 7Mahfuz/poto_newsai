"""Review queue day filter, saved news scans, and no second draft (and AI bill) for the same news."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import DraftJob, GeneratedArticle, RawArticle, Source
from app.services import potomac24_scan, scan_store

NOW = datetime.now(timezone.utc)


def _draft(db, url, created_at=None, status="draft", headline="Acme raises $5M"):
    src = db.query(Source).first()
    if src is None:
        src = Source(name="TEDCO", url="https://tedco.test/rss")
        db.add(src)
        db.flush()
    raw = db.query(RawArticle).filter_by(url=url).first()
    if raw is None:
        raw = RawArticle(source_id=src.id, url=url, title=headline, text="x" * 400, content_hash=url, status="used")
        db.add(raw)
        db.flush()
    gen = GeneratedArticle(headline=headline, slug=f"{headline}-{url}", body_md="b", category="Business", status=status, created_at=created_at or NOW)
    gen.sources = [raw]
    db.add(gen)
    db.commit()
    return gen


# ---- Review queue: day filter -------------------------------------------------------------------------------
def test_queue_shows_only_the_chosen_days(api, db):
    today = _draft(db, "https://a.test/today", headline="Today")
    _draft(db, "https://a.test/old", created_at=NOW - timedelta(days=5), headline="Five days ago")
    day = scan_store_day(today.created_at)

    r = api.get("/api/articles", params={"date_from": day, "date_to": day}).json()
    assert [a["headline"] for a in r["items"]] == ["Today"]
    assert r["counts"] == {"draft": 1}  # tab counts follow the days

    week = scan_store_day(NOW - timedelta(days=7))
    r = api.get("/api/articles", params={"date_from": week, "date_to": day}).json()
    assert r["total"] == 2
    # The menu badge asks without days: every draft counts
    assert api.get("/api/articles", params={"size": 1}).json()["counts"] == {"draft": 2}


def scan_store_day(dt):
    from app.services import daily_desk

    return daily_desk.eastern_day(dt).isoformat()


# ---- Saved scans --------------------------------------------------------------------------------------------
SCAN = {
    "scanned_at": NOW.isoformat(),
    "items": [
        {"url": "https://a.test/written", "title": "Written", "org_id": "o", "org_name": "TEDCO", "feed_id": "f",
         "feed_label": "News", "feed_url": "https://a.test/rss"},
        {"url": "https://a.test/new", "title": "New", "org_id": "o", "org_name": "TEDCO", "feed_id": "f",
         "feed_label": "News", "feed_url": "https://a.test/rss"},
    ],
    "events": [],
    "feeds": [],
}


@pytest.fixture
def fake_scan(monkeypatch):
    calls = []
    monkeypatch.setattr(potomac24_scan, "scan", lambda orgs, ids=None: calls.append(1) or {**SCAN, "items": [dict(i) for i in SCAN["items"]]})
    return calls


def test_a_scan_is_saved_and_shown_again_without_reading_the_feeds(api, db, fake_scan):
    assert api.get("/api/sources/potomac24/scan").json() is None  # never scanned: the page offers Fetch
    gen = _draft(db, "https://a.test/written")

    fresh = api.post("/api/sources/potomac24/scan", json={}).json()
    assert len(fake_scan) == 1
    marks = {i["url"]: i["article_id"] for i in fresh["items"]}
    assert marks == {"https://a.test/written": gen.id, "https://a.test/new": None}

    saved = api.get("/api/sources/potomac24/scan").json()
    assert len(fake_scan) == 1  # no feeds read
    assert [i["title"] for i in saved["items"]] == ["Written", "New"]
    assert saved["items"][0]["article_id"] == gen.id

    # A draft written later is marked on the saved list too
    later = _draft(db, "https://a.test/new", headline="New")
    assert api.get("/api/sources/potomac24/scan").json()["items"][1]["article_id"] == later.id
    # The covered companies have their own saved scan
    assert api.get("/api/sources/potomac24/scan", params={"group": "companies"}).json() is None


def test_a_scan_of_a_few_organizations_does_not_replace_the_saved_list(api, db, fake_scan):
    api.post("/api/sources/potomac24/scan", json={})
    scan_store.save(db, "potomac24:core", {**SCAN, "items": SCAN["items"][:1]})
    api.post("/api/sources/potomac24/scan", json={"org_ids": ["o"]})
    assert len(api.get("/api/sources/potomac24/scan").json()["items"]) == 1


# ---- No second draft for the same news ----------------------------------------------------------------------
PICK = {"url": "https://a.test/written", "title": "Written", "outlet": "TEDCO", "feed_url": None, "category": "Business",
        "summary": None, "published_at": None, "image_url": None}


def test_picking_news_that_already_has_a_draft_points_to_it(api, db, monkeypatch):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "run", lambda job_id: None)
    gen = _draft(db, "https://a.test/written")
    r = api.post("/api/stories/compose-picked", json={"items": [PICK]})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["article_id"] == gen.id and "already exists" in detail["message"]
    assert db.query(DraftJob).count() == 0  # nothing was sent to the AI

    # Write again: the editor asked for a new version
    r = api.post("/api/stories/compose-picked", json={"items": [PICK], "force": True})
    assert r.status_code == 202
    # ...and pressing it twice while it is being written doesn't start a second one
    r = api.post("/api/stories/compose-picked", json={"items": [PICK], "force": True})
    assert r.status_code == 409 and "being written" in r.json()["detail"]


def test_a_new_combination_of_articles_is_written(api, db, monkeypatch):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "run", lambda job_id: None)
    _draft(db, "https://a.test/written")
    other = {**PICK, "url": "https://a.test/other", "title": "Other"}
    assert api.post("/api/stories/compose-picked", json={"items": [PICK, other]}).status_code == 202
