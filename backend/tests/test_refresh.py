"""Review queue "Refresh news" for chosen days: just the new ones, or a full rewrite of drafts still in review."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import DeskItem, DraftJob, GeneratedArticle
from app.services import daily_desk, draft_jobs

NOW = datetime.now(timezone.utc)
TODAY = daily_desk.eastern_day(NOW)


@pytest.fixture
def quiet(monkeypatch):
    """No feeds read, no AI called: the scan finds nothing new and draft jobs only queue."""
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, errors, *a, **k: {"found": 3, "new": 0})
    monkeypatch.setattr(draft_jobs, "run", lambda job_id: None)


def _item(db, url, status="older", published_at=NOW, article=None):
    d = DeskItem(url=url, title=url, title_key=url, org_name="TEDCO", section="news", status=status, attempts=0,
                 published_at=published_at, found_at=NOW, article_id=article.id if article else None)
    db.add(d)
    db.commit()
    return d


def _article(db, status="draft"):
    a = GeneratedArticle(headline="h", slug=f"h-{status}-{db.query(GeneratedArticle).count()}", body_md="b",
                         category="Business", status=status)
    db.add(a)
    db.commit()
    return a


def test_just_new_ones_writes_only_news_without_a_draft(db, quiet):
    written = _article(db)
    _item(db, "https://a.test/has-draft", status="drafted", article=written)
    _item(db, "https://a.test/no-draft")
    _item(db, "https://a.test/last-week", published_at=NOW - timedelta(days=8))  # outside the days
    daily_desk.begin_refresh(db, TODAY, TODAY, "new")
    state = daily_desk.run_refresh(db, TODAY, TODAY, "new")
    assert state["status"] == "done"
    assert state["stats"]["writing"] == 1 and state["stats"]["kept"] == 1 and state["stats"]["removed"] == 0
    assert [j.title for j in db.query(DraftJob)] == ["https://a.test/no-draft"]
    assert db.get(GeneratedArticle, written.id) is not None


def test_full_refresh_rewrites_drafts_in_review_but_keeps_approved_ones(db, quiet):
    in_review, approved = _article(db), _article(db, "approved")
    a = _item(db, "https://a.test/in-review", status="drafted", article=in_review)
    _item(db, "https://a.test/approved", status="drafted", article=approved)
    daily_desk.begin_refresh(db, TODAY, TODAY, "full")
    state = daily_desk.run_refresh(db, TODAY, TODAY, "full")
    assert state["stats"]["removed"] == 1 and state["stats"]["kept"] == 1 and state["stats"]["writing"] == 1
    assert db.get(GeneratedArticle, in_review.id) is None
    assert db.get(GeneratedArticle, approved.id) is not None
    db.refresh(a)
    assert a.status == "writing" and a.article_id is None


def test_one_refresh_at_a_time_and_progress_is_readable(api, db, monkeypatch):
    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: None})())
    day = TODAY.isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "mode": "new"})
    assert r.status_code == 202 and r.json()["status"] == "running"
    assert api.post("/api/desk/refresh", json={"date_from": day, "date_to": day}).status_code == 409
    assert api.get("/api/desk/refresh").json()["mode"] == "new"
    future = (TODAY + timedelta(days=3)).isoformat()
    assert api.post("/api/desk/refresh", json={"date_from": future, "date_to": future}).status_code == 422


def _post(db, url, status="older", published_at=NOW, article=None, extra=None):
    d = DeskItem(url=url, title=url, title_key=url, org_name="TEDCO", section="news", status=status, attempts=0,
                 channel="linkedin", published_at=published_at, found_at=NOW, extra=extra or {"post": {"url": url}},
                 article_id=article.id if article else None)
    db.add(d)
    db.commit()
    return d


def test_full_refresh_clears_the_days_website_news_and_social_posts_at_once(db):
    site, post, approved, manual = _article(db), _article(db), _article(db, "approved"), _article(db)
    _item(db, "https://a.test/site", status="drafted", article=site)
    _post(db, "https://www.linkedin.com/posts/tedco-1", status="drafted", article=post)
    _item(db, "https://a.test/not-written")
    keep = _item(db, "https://a.test/approved", status="drafted", article=approved)
    hidden = _item(db, "https://a.test/dismissed", status="dismissed")
    older = _item(db, "https://a.test/last-week", published_at=NOW - timedelta(days=8))
    stats = daily_desk.wipe_days(db, TODAY, TODAY, "p24", social_from=TODAY)
    assert stats == {"removed": 2, "cleared": 3}
    assert {a.id for a in db.query(GeneratedArticle)} == {approved.id, manual.id}  # a transcript draft stays
    assert {d.id for d in db.query(DeskItem)} == {keep.id, hidden.id, older.id}


def test_full_refresh_keeps_posts_it_cannot_read_again_but_rewrites_their_drafts(db):
    post = _article(db)
    p = _post(db, "https://www.linkedin.com/posts/tedco-2", status="drafted", article=post)
    stats = daily_desk.wipe_days(db, TODAY, TODAY, "p24", social_from=None)
    assert stats == {"removed": 1, "cleared": 0}
    db.refresh(p)
    assert p.status == "older" and p.article_id is None


def test_full_refresh_clears_drafts_written_today_from_older_news(db):
    draft = _article(db)  # written today
    old = _item(db, "https://a.test/old-news", status="drafted", published_at=NOW - timedelta(days=3), article=draft)
    stats = daily_desk.wipe_days(db, TODAY, TODAY, "p24")
    assert stats == {"removed": 1, "cleared": 1}
    assert db.get(DeskItem, old.id) is None


def test_full_refresh_post_merged_into_a_cleared_story_goes_with_it(db):
    site = _item(db, "https://a.test/site-2")
    dup = _post(db, "https://www.linkedin.com/posts/tedco-3", status="duplicate", extra={"merged_into": site.id})
    daily_desk.wipe_days(db, TODAY, TODAY, "p24", social_from=TODAY)
    assert db.get(DeskItem, dup.id) is None


@pytest.mark.parametrize("apify", [False, True])
def test_full_refresh_endpoint_clears_before_answering(api, db, monkeypatch, apify):
    from app.services import social_posts

    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: None})())
    monkeypatch.setattr(social_posts, "configured", lambda: apify)
    monkeypatch.setattr(social_posts, "pages", lambda db, org_ids=None, stream="p24": {"linkedin": [{"url": "https://www.linkedin.com/company/tedco"}], "facebook": []})
    _item(db, "https://a.test/site-3", status="drafted", article=_article(db))
    p = _post(db, "https://www.linkedin.com/posts/tedco-4")
    day = TODAY.isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "mode": "full"})
    assert r.status_code == 202
    stats = r.json()["stats"]
    assert stats["removed"] == 1
    db.expire_all()
    assert db.query(GeneratedArticle).count() == 0
    left = [d.id for d in db.query(DeskItem)]
    if apify:  # the posts are read again: they go too, and Get social posts shows it running
        assert stats["cleared"] == 2 and stats["social_from"] == day and left == []
        assert social_posts.state(db)["status"] == "running"
    else:  # can't be read again: kept
        assert stats["cleared"] == 1 and "social_kept" in stats and left == [p.id]


def test_full_refresh_reads_the_posts_again_after_the_websites(db, quiet, monkeypatch):
    from app.services import social_posts

    order = []
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, errors, *a, **k: order.append("websites") or {"found": 1, "new": 1})
    monkeypatch.setattr(social_posts, "run", lambda db, base_url=None, stream="p24": order.append("posts") or {"status": "done", "stats": {"posts": 4}})
    daily_desk.begin_refresh(db, TODAY, TODAY, "full")
    state = daily_desk.run_refresh(db, TODAY, TODAY, "full", reread_social=True)
    assert order == ["websites", "posts"]
    assert state["status"] == "done" and state["stats"]["posts"] == 4


def test_just_new_ones_for_one_organization_reads_its_posts_too(api, db, monkeypatch):
    from app.services import social_posts

    started = []
    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: started.append(kw["args"])})())
    monkeypatch.setattr(social_posts, "configured", lambda: True)
    monkeypatch.setattr(social_posts, "pages", lambda db, org_ids=None, stream="p24": {"linkedin": [{"url": "https://www.linkedin.com/company/tedco"}],
                                                                          "facebook": [{"url": "https://www.facebook.com/MDTEDCO"}]})
    day = TODAY.isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "mode": "new", "social": True})
    assert r.status_code == 202, r.text
    assert r.json()["stats"]["social_from"] == day
    assert started[0][-1] is True  # the background run reads the posts after the websites
    assert social_posts.state(db)["status"] == "running"


def test_just_new_ones_without_posts_or_when_apify_is_not_set_up(api, db, monkeypatch):
    from app.services import social_posts

    started = []
    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: started.append(kw["args"])})())
    day = TODAY.isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "mode": "new"})
    assert r.status_code == 202 and started[-1][-1] is False and social_posts.state(db) is None
    monkeypatch.setattr(social_posts, "configured", lambda: False)
    daily_desk._set_refresh(db, {**daily_desk.refresh_state(db), "status": "done"})  # the first one finished
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "mode": "new", "social": True})
    assert r.status_code == 202 and started[-1][-1] is False
    assert "Social posts aren't set up" in r.json()["stats"]["social_kept"]  # said, not silently skipped
