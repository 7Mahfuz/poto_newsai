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
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, errors: {"found": 3, "new": 0})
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
