from datetime import datetime, timedelta, timezone

import pytest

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

    monkeypatch.setattr(sources_api, "fetch_and_extract", lambda url, http, apify=False: None)
    r = api.post("/api/sources/read", json={"url": "https://a.test/page"})
    assert r.status_code == 200
    assert r.json()["ok"] is False and "readable" in r.json()["error"]


# ---- Writing a draft from picked scan items --------------------------------

def _fake_doc(url, http):
    from app.services.extract import Extracted

    if "paywall" in url:
        return None
    return Extracted(text=f"Full article text for {url}. " * 30, title="Page title", author="Reporter", published_at=None, image_url=None)


@pytest.fixture
def jobs_inline(sqlite_session_factory, monkeypatch):
    """Run writing jobs immediately (no thread) against the test database."""
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    return draft_jobs


def _fake_generate_factory(seen):
    from app.models import GeneratedArticle

    def fake_generate(db_, sources, style_note=None):
        seen["sources"] = [(a.title, a.source.name, a.status) for a in sources]
        seen["style_note"] = style_note
        gen = GeneratedArticle(headline="Composed", slug="composed", body_md="Body")
        db_.add(gen)
        db_.commit()
        return gen

    return fake_generate


def test_compose_picked_runs_in_background_and_writes_one_draft(api, db, monkeypatch, jobs_inline):
    import app.services.picked as picked
    from app.models import RawArticle, Source

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)
    seen = {}
    monkeypatch.setattr(jobs_inline, "generate_from_sources", _fake_generate_factory(seen))
    db.add(Source(name="Fishbowl", url="https://fishbowl.test/feed/"))
    db.commit()

    r = api.post("/api/stories/compose-picked", json={"tone": "brief", "items": [
        {"url": "https://fishbowl.test/a", "title": "A", "outlet": "Baltimore Fishbowl", "feed_url": "https://fishbowl.test/feed",
         "published_at": "2026-11-27T12:00:00Z"},
        {"url": "https://bizjournals.test/b", "title": "B", "outlet": "bizjournals.test", "feed_url": "https://bing.test/rss"},
        {"url": "https://paper.test/paywall", "title": "C", "outlet": "Paper"},
        {"url": "https://paper.test/paywall", "title": "C", "outlet": "Paper"},
    ]})
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "queued" and r.json()["picked"] == 3  # the duplicate pick is dropped

    jobs = api.get("/api/draft-jobs").json()
    assert len(jobs) == 1
    job = jobs[0]
    assert job["status"] == "done" and job["headline"] == "Composed" and job["article_id"]
    assert job["used"] == 2 and [s["title"] for s in job["skipped"]] == ["C"]
    assert job["created_at"].endswith(("Z", "+00:00"))
    # A saved source is credited by its own name; an unknown outlet gets a hidden holder source.
    assert seen["sources"] == [("A", "Fishbowl", "picked"), ("B", "bizjournals.test", "picked")]
    assert seen["style_note"]
    assert db.query(RawArticle).count() == 2
    hidden = db.query(Source).filter(Source.type == "manual").one()
    assert hidden.active is False
    assert all(s["type"] != "manual" for s in api.get("/api/sources").json())

    # Finished jobs can be cleared from the list.
    assert api.post("/api/draft-jobs/clear-finished").status_code == 204
    assert api.get("/api/draft-jobs").json() == []


def test_job_with_nothing_readable_fails_and_can_be_retried(api, db, monkeypatch, jobs_inline):
    import app.services.picked as picked
    from app.models import RawArticle

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)
    api.post("/api/stories/compose-picked", json={"items": [{"url": "https://paper.test/paywall", "title": "C", "outlet": "Paper"}]})
    job = api.get("/api/draft-jobs").json()[0]
    assert job["status"] == "failed" and "could be read" in job["error"]
    assert job["skipped"][0]["reason"]
    assert db.query(RawArticle).count() == 0

    r = api.post(f"/api/draft-jobs/{job['id']}/retry")
    assert r.status_code == 202
    jobs = api.get("/api/draft-jobs").json()
    assert [j["id"] for j in jobs] == [r.json()["id"]]  # the old job is replaced by the retry


def test_ai_failure_is_reported_in_plain_words(api, monkeypatch, jobs_inline):
    import app.services.picked as picked
    from app.services.llm.router import LLMError

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)

    def boom(*a, **k):
        raise LLMError("gemini: 429 RESOURCE_EXHAUSTED quota | groq: rate limit")

    monkeypatch.setattr(jobs_inline, "generate_from_sources", boom)
    api.post("/api/stories/compose-picked", json={"items": [{"url": "https://a.test/x", "title": "X", "outlet": "A"}]})
    job = api.get("/api/draft-jobs").json()[0]
    # A rate limit isn't a failure: the job waits and starts again by itself.
    assert job["status"] == "waiting" and "rate-limited" in job["error"] and "by itself" in job["error"]
    assert job["ai_waits"] == 1 and job["retry_at"].endswith(("Z", "+00:00"))


def _rate_limited_job(api, monkeypatch, jobs_inline, url="https://a.test/x"):
    import app.services.picked as picked
    from app.services.llm.router import LLMError

    monkeypatch.setattr(picked, "fetch_and_extract", _fake_doc)

    def busy(*a, **k):
        raise LLMError("All providers failed: gemini: rate limited (all 2 key(s) are rate-limited) | groq: 429")

    monkeypatch.setattr(jobs_inline, "generate_from_sources", busy)
    return api.post("/api/stories/compose-picked", json={"items": [{"url": url, "title": "X", "outlet": "A"}]}).json()["id"]


def test_waiting_job_starts_again_when_the_others_are_done_and_the_ai_is_back(api, db, monkeypatch, jobs_inline):
    from app.models import DraftJob

    job_id = _rate_limited_job(api, monkeypatch, jobs_inline)
    monkeypatch.setattr(jobs_inline, "ai_ready", lambda: True)
    assert jobs_inline.resume_waiting(db) == 0  # not before its time
    assert api.post("/api/stories/compose-picked", json={"items": [{"url": "https://a.test/x", "title": "X", "outlet": "A"}]}).status_code == 409

    job = db.get(DraftJob, job_id)
    job.retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    other = DraftJob(title="Other", status="running", request={"items": []}, used=0, dismissed=False, started_at=datetime.now(timezone.utc))
    db.add(other)
    db.commit()
    assert jobs_inline.resume_waiting(db) == 0  # another story is still being written: it goes first
    other.status = "done"
    db.commit()
    monkeypatch.setattr(jobs_inline, "ai_ready", lambda: False)
    assert jobs_inline.resume_waiting(db) == 0  # every AI key is still resting

    monkeypatch.setattr(jobs_inline, "ai_ready", lambda: True)
    seen = {}
    monkeypatch.setattr(jobs_inline, "generate_from_sources", _fake_generate_factory(seen))
    assert jobs_inline.resume_waiting(db) == 1
    db.expire_all()
    job = db.get(DraftJob, job_id)
    assert job.status == "done" and job.article_id and job.error is None and job.retry_at is None


def test_waiting_longer_each_time_then_giving_up(api, db, monkeypatch, jobs_inline):
    from app.models import DraftJob

    job_id = _rate_limited_job(api, monkeypatch, jobs_inline)
    assert [jobs_inline.wait_minutes(n) for n in (1, 2, 3, 4, 5, 9)] == [2, 4, 8, 15, 30, 30]
    monkeypatch.setattr(jobs_inline, "ai_ready", lambda: True)
    for _ in range(jobs_inline.MAX_AI_WAITS):
        job = db.get(DraftJob, job_id)
        job.retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        assert jobs_inline.resume_waiting(db) == 1
        db.expire_all()
    job = db.get(DraftJob, job_id)
    assert job.status == "failed" and "stayed busy" in job.error and job.ai_waits == jobs_inline.MAX_AI_WAITS + 1


def test_waiting_job_can_start_now_or_be_removed(api, db, monkeypatch, jobs_inline):
    from app.models import DraftJob

    job_id = _rate_limited_job(api, monkeypatch, jobs_inline)
    seen = {}
    monkeypatch.setattr(jobs_inline, "generate_from_sources", _fake_generate_factory(seen))
    r = api.post(f"/api/draft-jobs/{job_id}/retry")  # Start now: same job, no timer
    assert r.status_code == 202 and r.json()["id"] == job_id
    db.expire_all()
    assert db.get(DraftJob, job_id).status == "done"

    job_id = _rate_limited_job(api, monkeypatch, jobs_inline, url="https://a.test/y")
    assert api.post(f"/api/draft-jobs/{job_id}/dismiss").status_code == 204
    db.expire_all()
    job = db.get(DraftJob, job_id)
    assert job.status == "failed" and job.dismissed
    monkeypatch.setattr(jobs_inline, "ai_ready", lambda: True)
    job.retry_at = None
    db.commit()
    assert jobs_inline.resume_waiting(db) == 0  # removed: it never starts again


def test_unfinished_jobs_are_marked_interrupted_at_startup(db):
    from app.models import DraftJob
    from app.services import draft_jobs

    db.add_all([
        DraftJob(title="Q", status="queued", request={"items": []}, used=0, dismissed=False),
        DraftJob(title="R", status="running", request={"items": []}, used=0, dismissed=False),
        DraftJob(title="D", status="done", request={"items": []}, used=1, dismissed=False),
        DraftJob(title="W", status="waiting", request={"items": []}, used=0, dismissed=False),
    ])
    db.commit()
    assert draft_jobs.recover_interrupted(db) == 2
    # A job waiting for the AI belongs to no thread: it carries on after the restart.
    assert {j.title: j.status for j in db.query(DraftJob)} == {"Q": "failed", "R": "failed", "D": "done", "W": "waiting"}


def test_running_job_cannot_be_dismissed(api, db):
    from app.models import DraftJob

    job = DraftJob(title="R", status="running", request={"items": []}, used=0, dismissed=False)
    db.add(job)
    db.commit()
    assert api.post(f"/api/draft-jobs/{job.id}/dismiss").status_code == 409


def test_scan_saved_sources(api, db, monkeypatch):
    from app.models import Source

    monkeypatch.setattr(potomac24_scan, "fetch_source", _fake_fetch)
    db.add_all([Source(name="On", url="https://on.test/feed"), Source(name="Off", url="https://off.test/feed", active=False)])
    db.commit()
    r = api.post("/api/sources/scan", json={"scope": "saved"})
    assert r.status_code == 200, r.text
    assert [f["org_name"] for f in r.json()["feeds"]] == ["On"]
    assert r.json()["items"][0]["feed_url"] == "https://on.test/feed"
