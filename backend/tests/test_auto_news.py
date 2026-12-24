"""Automatic news is off by default (owner 2026-12-18), and editors choose which organizations to read."""

import pytest

from app.models import DeskItem, GeneratedArticle, PipelineRun
from app.services import daily_desk, draft_jobs, pipeline, social_posts

from tests.test_daily_desk import NOW, _queued, scan_item


def _item(db, url, org_id, status="older", article=None):
    d = DeskItem(url=url, title=url, title_key=url, org_id=org_id, org_name=org_id, section="news", status=status,
                 attempts=0, published_at=NOW, found_at=NOW, article_id=article.id if article else None)
    db.add(d)
    db.commit()
    return d


def _draft(db):
    a = GeneratedArticle(headline="h", slug=f"h-{db.query(GeneratedArticle).count()}", body_md="b", category="Business", status="draft")
    db.add(a)
    db.commit()
    return a


# ---- the switch --------------------------------------------------------------------------------------------
def test_off_by_default_fresh_news_is_listed_not_queued(db):
    assert daily_desk.auto_news_enabled(db) is False
    stats = daily_desk.collect(db, {"items": [scan_item("https://a.test/new", "Fresh news", published_at=NOW)]}, NOW)
    assert stats["queued"] == 0 and stats["older"] == 1  # Write draft / Refresh news, never by itself


def test_scheduled_runs_do_nothing_while_off(db, monkeypatch, sqlite_session_factory):
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    ran = []
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, *a, **k: ran.append(("scan", k)) or {})
    monkeypatch.setattr(daily_desk, "step_write", lambda db, e, n, stream="p24": ran.append(("write", stream)) or {})
    monkeypatch.setattr("app.services.opportunity_story.step_cards", lambda db, e: {})
    for trigger in ("cron", "auto", "api"):
        with pytest.raises(pipeline.AutoOff):
            pipeline.run_pipeline(trigger)
    assert ran == [] and db.query(PipelineRun).count() == 0

    # An editor's "Collect new articles now" still runs, and writes the fresh ones straight away.
    pipeline.run_pipeline("manual")
    assert ran == [("scan", {"queue_fresh": True}), ("write", "p24")]

    with sqlite_session_factory() as s:
        daily_desk.set_auto_news(s, True)
    pipeline.run_pipeline("cron")
    assert ran[2:] == [("scan", {"queue_fresh": True}), ("write", "p24"), ("write", "medtech")]


def test_a_manual_run_lists_what_it_did_not_write(db, monkeypatch, sqlite_session_factory):
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, *a, **k: {})
    monkeypatch.setattr(daily_desk, "step_write", lambda db, e, n, stream="p24": {})  # the AI wrote none (cap / busy)
    monkeypatch.setattr("app.services.opportunity_story.step_cards", lambda db, e: {})
    item = _queued(db)
    pipeline.run_pipeline("manual")
    db.expire_all()
    assert db.get(DeskItem, item.id).status == "older"  # not left under "Being written" for an hourly run


def test_switching_off_lists_the_waiting_items(api, db):
    daily_desk.set_auto_news(db, True)
    item = _queued(db)
    assert api.put("/api/desk/settings", json={"auto_news": False}).json()["auto_news"] is False
    db.expire_all()
    assert db.get(DeskItem, item.id).status == "older"
    desk = api.get("/api/desk").json()
    assert desk["auto"]["hourly"] is False and desk["auto"]["auto_news"] is False
    assert api.get("/api/dashboard").json()["auto_news"] is False


def test_external_trigger_is_skipped_while_off(api, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "pipeline_trigger_token", "t0ken")
    r = api.post("/api/pipeline/trigger", headers={"X-Trigger-Token": "t0ken"})
    assert r.status_code == 200 and r.json()["mode"] == "skipped"


# ---- choosing organizations --------------------------------------------------------------------------------
def test_org_choices_lists_both_streams(api):
    p24 = api.get("/api/desk/orgs").json()["orgs"]
    assert p24 and all({"id", "name", "linkedin", "facebook"} <= set(o) for o in p24)
    assert [o["name"].lower() for o in p24] == sorted(o["name"].lower() for o in p24)
    general = api.get("/api/desk/orgs", params={"stream": "general"}).json()["orgs"]
    assert general and all(o["region"] in ("DC", "MD", "VA", "PA") for o in general)


def test_refresh_reads_and_writes_only_the_chosen_organizations(db, monkeypatch):
    monkeypatch.setattr(draft_jobs, "run", lambda job_id: None)
    seen = {}
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, org_ids=None, **k: seen.setdefault("orgs", org_ids) and {"orgs": 1})
    mine = _item(db, "https://a.test/mine", "tedco")
    other = _item(db, "https://b.test/other", "mips")
    today = daily_desk.eastern_day(NOW)
    daily_desk.begin_refresh(db, today, today, "new", org_ids={"tedco"}, org_names=["TEDCO"])
    state = daily_desk.run_refresh(db, today, today, "new")
    assert seen["orgs"] == {"tedco"}
    assert state["status"] == "done" and state["stats"]["writing"] == 1 and state["org_names"] == ["TEDCO"]
    db.expire_all()
    assert db.get(DeskItem, mine.id).status == "writing" and db.get(DeskItem, other.id).status == "older"


def test_full_refresh_clears_only_the_chosen_organizations(db):
    mine = _item(db, "https://a.test/mine", "tedco", status="drafted", article=_draft(db))
    other = _item(db, "https://b.test/other", "mips", status="drafted", article=_draft(db))
    today = daily_desk.eastern_day(NOW)
    stats = daily_desk.wipe_days(db, today, today, org_ids={"tedco"})
    assert stats == {"removed": 1, "cleared": 1}
    db.expire_all()
    assert db.get(DeskItem, mine.id) is None
    assert db.get(DeskItem, other.id).article_id is not None and db.query(GeneratedArticle).count() == 1


def test_refresh_refuses_organizations_no_longer_on_the_list(api, monkeypatch):
    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: None})())
    day = daily_desk.eastern_day(NOW).isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "org_ids": ["no-such-org"]})
    assert r.status_code == 422 and "Pick them again" in r.json()["detail"]
    some = api.get("/api/desk/orgs").json()["orgs"][0]
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "org_ids": [some["id"], "no-such-org"]})
    assert r.status_code == 202 and r.json()["org_ids"] == [some["id"]] and r.json()["org_names"] == [some["name"]]


def test_social_posts_read_only_the_chosen_organizations_pages(db, monkeypatch):
    monkeypatch.setattr(social_posts, "configured", lambda: True)
    every = social_posts.pages(db)
    with_page = next(p["org_id"] for p in every["linkedin"])
    only = social_posts.pages(db, {with_page})
    assert {p["org_id"] for p in only["linkedin"]} == {with_page} and len(only["linkedin"]) < len(every["linkedin"])
    state = social_posts.begin(db, ["linkedin"], org_ids={with_page}, org_names=["X"])
    assert state["pages"] == {"linkedin": 1} and state["org_ids"] == [with_page]
    social_posts._set(db, {**state, "status": "done"})
    with pytest.raises(social_posts.SocialError, match="chosen organizations"):
        social_posts.begin(db, ["linkedin"], org_ids={"no-pages-here"})


# ---- organization cards on the review page -----------------------------------------------------------------
def test_org_cards_count_drafts_in_review(api, db):
    from app.services import org_images

    org_images.remember_logo(db, "tedco", "https://logo.test/tedco.png", "linkedin")
    one, two, done, gone, loose = (_draft(db) for _ in range(5))
    done.status = "published"
    _item(db, "https://t.test/1", "tedco", "drafted", one)
    _item(db, "https://t.test/1b", "tedco", "duplicate", one)  # two pages of one story: one draft
    _item(db, "https://t.test/2", "tedco", "drafted", two)
    _item(db, "https://t.test/3", "tedco", "drafted", done)
    _item(db, "https://t.test/4", "left-the-list", "drafted", gone)
    r = api.get("/api/desk/orgs/drafts").json()
    assert {o["id"] for o in r["orgs"]} == {o["id"] for o in api.get("/api/desk/orgs").json()["orgs"]}
    first = r["orgs"][0]
    assert (first["id"], first["drafts"], first["logo"]) == ("tedco", 2, "https://logo.test/tedco.png") and first["latest_at"]
    assert all(o["drafts"] == 0 and o["latest_at"] is None for o in r["orgs"][1:])
    assert r["total"] == 4 and r["other"] == 2
    # the card's number is what the list shows when the card is pressed
    assert api.get("/api/articles", params={"stream": "p24", "status": "draft", "org": "tedco"}).json()["total"] == 2
    assert api.get("/api/desk/orgs/drafts", params={"stream": "general"}).json()["total"] == 0
