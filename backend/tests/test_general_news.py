"""General News: regional news websites (DC, MD, VA, PA) as a second stream beside Potomac24."""

from datetime import timedelta

from app.models import DeskItem, GeneratedArticle, GeneratedArticleSource, RawArticle, Source
from app.services import daily_desk, general_news
from tests.test_daily_desk import NOW, _queued, ai_images, fake, scan_item, stored_page  # noqa: F401 - fixtures


def _general_item(url, title, org_id, hours_ago=1):
    item = scan_item(url, title, published_at=NOW - timedelta(hours=hours_ago))
    item.update(org_id=org_id, org_name=org_id.upper())
    return item


def test_bundled_outlets_cover_the_four_states():
    outlets = general_news.outlets()
    assert outlets, "data/general_news_sources.json is missing or empty"
    assert {o["region"] for o in outlets} == set(general_news.REGIONS)
    orgs = general_news.organizations()
    # A news search ("mentions") lists other outlets' articles, so the draft credits the outlet.
    assert all(o["feeds"][0]["channel"] == ("mentions" if o["kind"] == "search" else "news") for o in orgs)
    assert len({o["id"] for o in orgs}) == len(orgs)


def test_without_the_hourly_run_general_news_is_listed_not_queued(api, db, monkeypatch, sqlite_session_factory):
    from app.services import pipeline

    old = _queued(db, url="https://g.test/old", title="Queued by an earlier hourly run")
    old.stream = "general"
    db.commit()
    stats = daily_desk.collect(db, {"items": [_general_item("https://wtop.test/9", "Fresh story", "general-wtop")]},
                               NOW, stream="general", regions={"general-wtop": "DC"})
    assert stats["queued"] == 0 and stats["older"] == 1  # waits for Get news / Write draft

    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, *a, **k: {})
    monkeypatch.setattr(daily_desk, "step_write", lambda db, e, n, stream="p24": {})
    daily_desk.set_auto_news(db, True)  # even with automatic news on, General News waits for Get news
    pipeline.run_pipeline("cron")
    db.expire_all()
    assert db.get(DeskItem, old.id).status == "older"  # not left under "Being written"
    assert api.get("/api/desk", params={"stream": "general"}).json()["auto"]["hourly"] is False


def test_collect_general_keeps_the_state_and_a_shorter_lookback(db, monkeypatch):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "general_auto", True)
    result = {"items": [
        _general_item("https://wtop.test/1", "Metro opens new station", "general-wtop", hours_ago=2),
        _general_item("https://mercury.test/1", "Assembly passes budget", "general-mercury", hours_ago=20),  # past 12 h
    ]}
    regions = {"general-wtop": "DC", "general-mercury": "VA"}
    stats = daily_desk.collect(db, result, NOW, stream="general", regions=regions)
    assert stats["queued"] == 1 and stats["older"] == 1
    by_url = {d.url: d for d in db.query(DeskItem)}
    assert by_url["https://wtop.test/1"].stream == "general" and by_url["https://wtop.test/1"].region == "DC"
    assert by_url["https://mercury.test/1"].status == "older" and by_url["https://mercury.test/1"].region == "VA"


def test_a_headline_already_on_the_potomac24_desk_is_not_written_twice(db):
    daily_desk.collect(db, {"items": [scan_item("https://tedco.test/a", "Acme raises $5M", published_at=NOW)]}, NOW)
    stats = daily_desk.collect(db, {"items": [_general_item("https://banner.test/a", "Acme Raises $5M", "general-banner")]},
                               NOW, stream="general", regions={"general-banner": "MD"})
    assert stats["duplicates"] == 1


def test_general_drafts_are_capped_kept_apart_and_filed_by_state(db, fake, stored_page, ai_images):
    p24 = _queued(db)
    general = [_queued(db, url=f"https://g.test/{n}", title=f"Story {n}") for n in range(3)]
    for g in general:
        g.stream, g.region = "general", "PA"
    stale = _queued(db, url="https://g.test/stale", title="Yesterday")
    stale.stream, stale.region, stale.published_at = "general", "PA", NOW - timedelta(hours=30)
    db.commit()

    assert [d.id for d in daily_desk._due(db, 10, NOW)] == [p24.id]  # each stream has its own queue
    stats = daily_desk.step_write(db, [], limit=2, stream="general")
    assert stats["written"] == 2 and stats["expired"] == 1 and stats["waiting"] == 1  # capped: one left for next run
    db.refresh(stale)
    assert stale.status == "older"  # too old to write automatically: Write draft on the desk
    drafted = db.query(DeskItem).filter(DeskItem.stream == "general", DeskItem.status == "drafted").all()
    for d in drafted:
        gen = db.get(GeneratedArticle, d.article_id)
        assert gen.stream == "general" and gen.region == "PA"
    db.refresh(p24)
    assert p24.status == "queued"  # untouched by the general run


def _draft(db, headline, *, stream="p24", region=None, source_hours_ago=None, written_hours_ago=0):
    gen = GeneratedArticle(headline=headline, slug=headline.lower(), body_md="b", status="draft", stream=stream, region=region,
                           created_at=NOW - timedelta(hours=written_hours_ago))
    db.add(gen)
    db.flush()
    if source_hours_ago is not None:
        src = db.query(Source).first() or Source(name="Outlet", url="https://outlet.test/feed")
        db.add(src)
        db.flush()
        raw = RawArticle(source_id=src.id, url=f"https://outlet.test/{gen.id}", title=headline, text="t",
                         published_at=NOW - timedelta(hours=source_hours_ago))
        db.add(raw)
        db.flush()
        db.add(GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=raw.id))
    db.commit()
    return gen


def test_review_pages_split_by_stream_filter_by_state_and_sort_by_source_date(api, db):
    day = daily_desk.eastern_day(NOW).isoformat()
    _draft(db, "Written first, newest source", source_hours_ago=1, written_hours_ago=3)
    _draft(db, "Written last, older source", source_hours_ago=10, written_hours_ago=0)
    _draft(db, "DC general", stream="general", region="DC", source_hours_ago=2)
    _draft(db, "PA general", stream="general", region="PA", source_hours_ago=1)

    # from the day before: just after midnight, "3 hours ago" is yesterday
    base = {"date_from": daily_desk.eastern_day(NOW - timedelta(days=1)).isoformat(), "date_to": day}
    p24 = api.get("/api/articles", params={**base, "stream": "p24"}).json()
    assert [a["headline"] for a in p24["items"]] == ["Written first, newest source", "Written last, older source"]
    written = api.get("/api/articles", params={**base, "stream": "p24", "sort": "written"}).json()
    assert [a["headline"] for a in written["items"]] == ["Written last, older source", "Written first, newest source"]

    general = api.get("/api/articles", params={**base, "stream": "general"}).json()
    assert [a["headline"] for a in general["items"]] == ["PA general", "DC general"]
    assert general["region_counts"] == {"DC": 1, "PA": 1} and general["counts"] == {"draft": 2}
    dc = api.get("/api/articles", params={**base, "stream": "general", "region": "DC"}).json()
    assert [a["headline"] for a in dc["items"]] == ["DC general"] and dc["items"][0]["region"] == "DC"
    assert dc["region_counts"] == {"DC": 1, "PA": 1}  # the state pills keep their counts


def test_review_page_filters_by_the_news_from_organizations(api, db):
    day = daily_desk.eastern_day(NOW).isoformat()
    tedco = _draft(db, "TEDCO story", source_hours_ago=1)
    mips = _draft(db, "MIPS story", source_hours_ago=2)
    _draft(db, "Picked by hand", source_hours_ago=3)  # no Daily Desk item: no organization
    for url, org, gen in (("https://t.test/1", "tedco", tedco), ("https://m.test/1", "mips", mips)):
        d = _queued(db, url=url, title=gen.headline)
        d.org_id, d.article_id, d.status = org, gen.id, "drafted"
    db.commit()

    base = {"date_from": day, "date_to": day, "stream": "p24"}
    assert api.get("/api/articles", params=base).json()["total"] == 3
    one = api.get("/api/articles", params={**base, "org": ["tedco"]}).json()
    assert [a["headline"] for a in one["items"]] == ["TEDCO story"] and one["counts"] == {"draft": 1}
    two = api.get("/api/articles", params={**base, "org": ["tedco", "mips"]}).json()
    assert [a["headline"] for a in two["items"]] == ["TEDCO story", "MIPS story"]


def test_desk_lists_each_stream_on_its_own(api, db):
    _queued(db)
    g = _queued(db, url="https://g.test/1", title="Regional story")
    g.stream, g.region = "general", "MD"
    db.commit()
    p24 = api.get("/api/desk").json()
    general = api.get("/api/desk", params={"stream": "general"}).json()
    assert [i["title"] for i in p24["items"]] == ["Acme raises $5M"]
    assert [(i["title"], i["region"]) for i in general["items"]] == [("Regional story", "MD")]
    assert general["stream"] == "general" and general["auto"]["max_per_run"] == 10
    assert [r["key"] for r in general["regions"]] == ["DC", "MD", "VA", "PA"]


def test_wire_roundups_are_not_stories():
    assert not general_news.is_story({"url": "https://www.inquirer.com/wires/ap/top-news-123.html", "title": "x"})
    assert not general_news.is_story({"url": "https://x.test/a", "title": "AP Top News at 1:03 p.m. EST"})
    assert general_news.is_story({"url": "https://www.inquirer.com/news/philly-budget.html", "title": "AP report finds..."})
