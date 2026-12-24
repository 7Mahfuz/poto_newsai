"""Daily desk: the hourly run over the Potomac24 list (sort, keep once, write, file, illustrate) and its API."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.models import AppSetting, DeskItem, GeneratedArticle, RawArticle, Source, Upload
from app.services import daily_desk, image_edit, p24_categories
from app.services.llm.router import LLMRouter

from tests.test_api_compose import ORIGINAL_BODY, TEXT_A

NOW = datetime.now(timezone.utc)


def scan_item(url, title, **kw):
    return {
        "url": url, "title": title, "summary": kw.get("summary"), "published_at": kw.get("published_at"),
        "event_start": kw.get("event_start"), "image_url": kw.get("image_url"), "org_id": "tedco", "org_name": "TEDCO",
        "feed_id": "f", "feed_label": "x", "feed_url": "https://feed.test/rss", "category": "Business",
        "channel": kw.get("channel", "news"),
    }


class Fake:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self, tags=None):
        self.tags = tags or {"categories": ["Funding", "maryland news", "Not a category"], "section": "funding",
                             "image_prompt": "A lab bench in Baltimore"}
        self.calls = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append(system[:40])
        if "You file a news draft for Potomac24" in system:
            return json.dumps(self.tags)
        if "meticulous news researcher" in system:
            return json.dumps({"facts": ["fact"], "quotes": [], "category": "Business"})
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        if "stock-photo" in system:
            return json.dumps({"queries": ["lab"]})
        ids = [int(p.split(" ")[0]) for p in user.split("SOURCE ")[1:] if p.split(" ")[0].isdigit()]
        return json.dumps({
            "headline": "TEDCO backs Baltimore startup", "dek": "d", "body_md": ORIGINAL_BODY, "summary": "s",
            "key_points": ["k"], "category": "Business", "tags": ["startups"],
            "fact_map": [{"claim": "c", "source_ids": ids}],
        })


@pytest.fixture
def fake(monkeypatch):
    from app.services import writer

    f = Fake()
    router = LLMRouter({"gemini": f}, {})
    monkeypatch.setattr(writer, "get_router", lambda: router)
    monkeypatch.setattr(daily_desk, "get_router", lambda: router)
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [
        writer.images.source_candidate(u, o, l) for u, o, l in refs
    ])
    # the site's category list isn't fetched in tests: the built-in snapshot is used
    from app.services import magazine

    monkeypatch.setattr(magazine, "taxonomy", lambda: (_ for _ in ()).throw(magazine.WPError("offline")))
    return f


@pytest.fixture
def stored_page(monkeypatch):
    """store_picks reads the page: here it always finds article text."""

    def store(db, picks, via_apify=False):
        out = []
        for p in picks:
            src = db.query(Source).filter_by(name=p.outlet).first() or Source(name=p.outlet, url=f"internal://picked/{p.outlet}", type="manual", active=False)
            db.add(src)
            db.flush()
            raw = RawArticle(source_id=src.id, url=p.url, title=p.title, text=TEXT_A, image_url=p.image_url, status="picked")
            raw.source = src
            db.add(raw)
            out.append(raw)
        db.flush()
        return out, []

    monkeypatch.setattr(daily_desk, "store_picks", store)


@pytest.fixture
def ai_images(monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: True)
    monkeypatch.setattr(image_edit, "generate", lambda description, text=None, **k: (b"\x89PNG fake", "image/png"))
    sent = []
    monkeypatch.setattr(image_edit, "download", lambda url: sent.append(url) or b"source photo bytes")
    monkeypatch.setattr(image_edit, "recreate", lambda data, description: (b"\x89PNG remade", "image/png"))
    return sent


# ---- sorting -----------------------------------------------------------------------------------------------
def test_classify_sorts_news_events_and_funding():
    assert daily_desk.classify(scan_item("u", "Founders Summit", event_start=NOW)) == "events"
    assert daily_desk.classify(scan_item("u", "Acme raises $5M seed round")) == "funding"
    assert daily_desk.classify(scan_item("u", "State opens new grant program")) == "funding"
    assert daily_desk.classify(scan_item("u", "Register now for our AI workshop")) == "events"
    assert daily_desk.classify(scan_item("u", "TEDCO names new board chair")) == "news"


def test_only_recent_news_and_upcoming_events_are_written_automatically():
    look = timedelta(hours=36)
    assert daily_desk.is_fresh({"published_at": NOW - timedelta(hours=5)}, NOW, look)
    assert not daily_desk.is_fresh({"published_at": NOW - timedelta(days=3)}, NOW, look)
    assert not daily_desk.is_fresh({"published_at": None}, NOW, look)  # undated: an editor decides
    assert daily_desk.is_fresh({"event_start": NOW + timedelta(days=10)}, NOW, look)
    assert not daily_desk.is_fresh({"event_start": NOW - timedelta(days=1)}, NOW, look)
    assert not daily_desk.is_fresh({"event_start": NOW + timedelta(days=120)}, NOW, look)


def test_collect_keeps_each_item_once_and_spots_repeated_headlines(db):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    result = {
        "items": [
            scan_item("https://a.test/1", "Acme raises $5M", published_at=NOW - timedelta(hours=2)),
            scan_item("https://bing.test/1", "Acme Raises $5M!", published_at=NOW - timedelta(hours=1)),  # same story
            scan_item("https://a.test/old", "Old news", published_at=NOW - timedelta(days=9)),
        ],
        "events": [scan_item("https://a.test/ev", "Demo day", event_start=NOW + timedelta(days=5), channel="events")],
    }
    stats = daily_desk.collect(db, result, NOW)
    assert stats == {"found": 4, "new": 4, "queued": 2, "older": 1, "duplicates": 1, "joined_posts": 0}
    by_url = {d.url: d for d in db.query(DeskItem)}
    assert by_url["https://a.test/1"].section == "funding"
    assert by_url["https://a.test/ev"].section == "events"
    assert by_url["https://a.test/old"].status == "older"
    assert daily_desk.collect(db, result, NOW)["new"] == 0  # the next hour finds nothing new


# ---- writing -----------------------------------------------------------------------------------------------
def _queued(db, **kw):
    d = DeskItem(url=kw.get("url", "https://a.test/1"), title=kw.get("title", "Acme raises $5M"), title_key="k",
                 org_name="TEDCO", section=kw.get("section", "news"), status="queued", attempts=0,
                 published_at=NOW - timedelta(hours=1), image_url=kw.get("image_url", "https://a.test/photo.jpg"),
                 event_start=kw.get("event_start"), summary=kw.get("summary"), extra=kw.get("extra"), found_at=NOW)
    db.add(d)
    db.commit()
    return d


def test_write_files_the_draft_keeps_the_real_photo_and_adds_the_news_card(db, fake, stored_page, ai_images):
    item = _queued(db)
    errors = []
    stats = daily_desk.step_write(db, errors, limit=5)
    assert stats["written"] == 1 and not errors
    db.refresh(item)
    assert item.status == "drafted"
    gen = db.get(GeneratedArticle, item.article_id)
    # Real categories only, in the AI's order, main first
    assert gen.p24_categories == ["Funding", "Maryland News"]
    assert item.section == "funding"  # the AI read the story and moved it from News
    # The story's real photo stays the default; the Potomac24 news card is offered next. No AI picture or
    # remake is made on its own (the client found them fake).
    cands = gen.image_candidates
    assert gen.image_url == "https://a.test/photo.jpg" and cands[0]["provider"] == "source"
    assert ai_images == []
    card = next(c for c in cands if c["provider"] == "card")
    assert card["safe"] and card["card"]["org_name"] == "TEDCO" and card["card"]["label"] == "Funding"
    assert not any(c.get("ai_generated") or c.get("ai_edited") for c in cands)
    assert db.query(Upload).count() == 1  # the writer's card was redrawn with the organization, not kept twice


def test_post_photos_and_logo_go_to_the_pictures_and_the_card(db, fake, stored_page, ai_images, monkeypatch):
    from app.services import news_card

    logos = []
    real_candidate = news_card.candidate
    monkeypatch.setattr(news_card, "candidate", lambda db_, headline, label=None, org_name=None, logo_url=None, base_url=None:
                        logos.append(logo_url) or real_candidate(db_, headline, label, org_name, None, base_url))
    post = {"images": ["https://a.test/photo.jpg", "https://media.test/2.jpg"], "logo_url": "https://media.test/logo.png"}
    item = _queued(db)
    daily_desk.step_write(db, [], limit=5)
    db.refresh(item)
    gen = db.get(GeneratedArticle, item.article_id)
    item.extra = {"post": post}  # as if the draft came from a LinkedIn post with two photos and the page's logo
    daily_desk.story_pictures(db, gen, item)
    urls = [c["url"] for c in gen.image_candidates]
    assert "https://media.test/2.jpg" in urls  # the post's second photo is offered too
    assert logos[-1] == "https://media.test/logo.png"  # the page's logo goes on the card
    assert ai_images == []


def test_without_a_source_photo_the_news_card_is_chosen(db, fake, stored_page, ai_images):
    item = _queued(db, image_url=None)
    daily_desk.step_write(db, [], limit=5)
    gen = db.get(GeneratedArticle, db.get(DeskItem, item.id).article_id)
    assert gen.image_url and gen.image_url.endswith(f"/api/uploads/{db.query(Upload).one().id}")
    assert gen.image_credit == "Potomac24" and ai_images == []


def test_a_dated_event_stays_an_event_and_gets_the_events_category(db, fake, stored_page, monkeypatch):
    fake.tags = {"categories": ["Maryland News"], "section": "news", "image_prompt": ""}
    monkeypatch.setattr(image_edit, "available", lambda: False)
    item = _queued(db, section="events", event_start=NOW + timedelta(days=3))
    daily_desk.step_write(db, [], limit=5)
    db.refresh(item)
    assert item.section == "events"
    assert db.get(GeneratedArticle, item.article_id).p24_categories == ["Events", "Maryland News"]


def test_an_event_page_without_article_text_is_written_from_its_listing(db, fake, monkeypatch):
    monkeypatch.setattr(daily_desk, "store_picks", lambda db, picks, via_apify=False: ([], []))
    monkeypatch.setattr(image_edit, "available", lambda: False)
    item = _queued(
        db, url="https://a.test/events/demo", title="Spring Demo Day", section="events", event_start=NOW + timedelta(days=3),
        extra={"event_location": "Columbia, MD", "event_description": "Twelve startups pitch to investors. " * 5},
    )
    daily_desk.step_write(db, [], limit=5)
    db.refresh(item)
    assert item.status == "drafted"
    raw = db.query(RawArticle).filter_by(url="https://a.test/events/demo").one()
    assert "Location: Columbia, MD" in raw.text and raw.status == "picked"


def test_a_news_page_without_text_is_skipped_with_the_reason(db, fake, monkeypatch):
    from app.services.picked import Skipped

    monkeypatch.setattr(daily_desk, "store_picks", lambda db, picks, via_apify=False: ([], [Skipped(picks[0].url, "t", "paywall")]))
    item = _queued(db)
    stats = daily_desk.step_write(db, [], limit=5)
    db.refresh(item)
    assert stats["skipped"] == 1 and item.status == "skipped" and "paywall" in item.error


def test_a_failed_item_is_retried_later_then_left_for_an_editor(db, fake, stored_page, monkeypatch):
    from app.services import writer

    monkeypatch.setattr(daily_desk, "generate_from_sources", lambda *a, **k: (_ for _ in ()).throw(writer.LLMError("429 rate limit")))
    item = _queued(db)
    errors = []
    daily_desk.step_write(db, errors, limit=5)
    db.refresh(item)
    assert item.status == "failed" and item.attempts == 1 and "rate-limited" in item.error
    assert daily_desk._due(db, 5, NOW) == []  # not again within the hour
    assert [d.id for d in daily_desk._due(db, 5, NOW + timedelta(hours=2))] == [item.id]
    item.attempts = daily_desk.MAX_ATTEMPTS
    db.commit()
    assert daily_desk._due(db, 5, NOW + timedelta(hours=2)) == []


# ---- the pipeline ------------------------------------------------------------------------------------------
def test_free_sources_are_paused_unless_switched_on(db, monkeypatch, sqlite_session_factory):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    from app.services import pipeline

    ran = []
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, *a, **k: ran.append("scan") or {})
    monkeypatch.setattr(daily_desk, "step_scan_general", lambda db, e, *a, **k: ran.append("general_scan") or {})
    monkeypatch.setattr(daily_desk, "step_write", lambda db, e, n, stream="p24": ran.append(
        "write" if stream == "p24" else f"{stream}_write:{n}") or {})
    monkeypatch.setattr(pipeline, "step_fetch", lambda *a, **k: ran.append("fetch") or {})
    monkeypatch.setattr(pipeline, "step_extract", lambda *a, **k: ran.append("extract") or {})
    monkeypatch.setattr(pipeline, "cluster_new_articles", lambda *a, **k: ran.append("cluster") or {})
    monkeypatch.setattr(pipeline, "step_generate", lambda *a, **k: ran.append("generate") or {})

    from app.config import get_settings

    pipeline.run_pipeline("cron")
    # General News is not read by the hourly run unless general_auto is on (editors press Get news).
    assert ran == ["scan", "write", "medtech_write:3"]

    ran.clear()
    monkeypatch.setattr(get_settings(), "medtech_auto", False)
    monkeypatch.setattr(get_settings(), "general_auto", True)
    pipeline.run_pipeline("cron")
    # With it on, General News runs after the Potomac24 list, capped per run.
    assert ran == ["scan", "write", "general_scan", "general_write:10"]

    ran.clear()
    with sqlite_session_factory() as s:
        daily_desk.set_free_sources(s, True)
    pipeline.run_pipeline("cron")
    assert ran == ["scan", "write", "general_scan", "general_write:10", "fetch", "extract", "cluster", "generate"]


def test_general_news_waits_when_the_ai_is_busy_with_potomac24(db, monkeypatch, sqlite_session_factory):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    from app.config import get_settings
    from app.models import PipelineRun
    from app.services import pipeline

    ran = []
    monkeypatch.setattr(get_settings(), "general_auto", True)
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(daily_desk, "step_scan", lambda db, e, *a, **k: {})
    monkeypatch.setattr(daily_desk, "step_scan_general", lambda db, e, *a, **k: {})
    monkeypatch.setattr(daily_desk, "step_write", lambda db, e, n, stream="p24": ran.append(stream) or {"ai_busy": True})
    run = pipeline.run_pipeline("cron")
    assert ran == ["p24"]  # general news was not written: Potomac24 drafts go first
    with sqlite_session_factory() as s:
        assert s.get(PipelineRun, run.id).stats["general_write"]["ai_busy"] is True


# ---- categories --------------------------------------------------------------------------------------------
def test_category_names_are_matched_loosely_and_capped():
    cats = p24_categories.snapshot()
    assert p24_categories.normalize(["tech - ai", "Washington DC News", "funding", "Funding", "Events", "Health"], cats) == [
        "Tech – AI", "Washington, D.C. News", "Funding",
    ]
    assert p24_categories.section_for(["Maryland News", "Pitch Competitions"]) == "events"


def test_last_category_list_read_from_the_site_is_kept(db, monkeypatch):
    from app.services import magazine

    monkeypatch.setattr(magazine, "taxonomy", lambda: {"categories": [
        {"id": 1, "name": "Business", "parent": 0, "special": False},
        {"id": 2, "name": "Funding", "parent": 1, "special": False},
        {"id": 3, "name": "Editors Pick", "parent": 0, "special": True},
    ]})
    cats, origin = p24_categories.load(db)
    assert origin == "site" and [c["name"] for c in cats] == ["Business", "Funding"] and cats[1]["parent"] == "Business"
    monkeypatch.setattr(magazine, "taxonomy", lambda: (_ for _ in ()).throw(magazine.WPError("blocked")))
    cats, origin = p24_categories.load(db)
    assert origin == "saved" and len(cats) == 2


# ---- API ---------------------------------------------------------------------------------------------------
def test_desk_api_lists_today_by_section_and_edits_items(api, db, fake):
    gen = GeneratedArticle(headline="H", slug="h", body_md="b", status="draft", p24_categories=["Funding"],
                           image_url="https://a.test/p.jpg",
                           image_candidates=[{"url": "https://a.test/p.jpg", "provider": "source"}, {"url": "u2", "ai_generated": True}])
    db.add(gen)
    db.flush()
    db.add_all([
        DeskItem(url="https://a.test/1", title="Acme raises", title_key="a", org_name="TEDCO", section="funding",
                 status="drafted", attempts=0, article_id=gen.id, found_at=NOW),
        DeskItem(url="https://a.test/2", title="Older", title_key="b", org_name="TEDCO", section="news", status="older",
                 attempts=0, found_at=NOW),
        DeskItem(url="https://a.test/3", title="Last week", title_key="c", org_name="TEDCO", section="news",
                 status="older", attempts=0, found_at=NOW - timedelta(days=3)),
    ])
    db.commit()

    r = api.get("/api/desk")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {i["title"] for i in body["items"]} == {"Acme raises", "Older"}
    drafted = next(i for i in body["items"] if i["status"] == "drafted")
    assert drafted["article"]["has_source_image"] and drafted["article"]["has_ai_image"]
    assert drafted["article"]["p24_categories"] == ["Funding"]
    assert body["days"][0]["day"] == body["today"] and body["days"][0]["total"] == 2

    earlier = (daily_desk.eastern_day(NOW) - timedelta(days=3)).isoformat()
    assert [i["title"] for i in api.get(f"/api/desk?day={earlier}").json()["items"]] == ["Last week"]

    older = next(i for i in body["items"] if i["status"] == "older")
    assert api.patch(f"/api/desk/items/{older['id']}", json={"section": "events"}).json()["section"] == "events"
    assert api.patch(f"/api/desk/items/{older['id']}", json={"action": "dismiss"}).json()["status"] == "dismissed"
    assert api.patch(f"/api/desk/items/{older['id']}", json={"action": "restore"}).json()["status"] == "older"
    assert api.post(f"/api/desk/items/{drafted['id']}/write").status_code == 409  # it has a draft already


def test_desk_settings_switch_free_sources(api):
    assert api.get("/api/desk/settings").json() == {"free_sources": False, "auto_news": False}
    assert api.put("/api/desk/settings", json={"free_sources": True}).json() == {"free_sources": True, "auto_news": False}
    assert api.put("/api/desk/settings", json={"auto_news": True}).json() == {"free_sources": True, "auto_news": True}


def test_desk_item_waiting_for_the_ai_is_left_to_its_job(api, db, fake, stored_page, monkeypatch, sqlite_session_factory):
    from app.models import DraftJob
    from app.services import draft_jobs, writer

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    monkeypatch.setattr(daily_desk, "generate_from_sources", lambda *a, **k: (_ for _ in ()).throw(writer.LLMError("429 rate limit")))
    item = _queued(db)
    item.status = "older"
    db.commit()
    assert api.post(f"/api/desk/items/{item.id}/write").status_code == 202
    job = api.get("/api/draft-jobs").json()[0]
    assert job["status"] == "waiting"
    db.expire_all()
    item = db.get(DeskItem, item.id)
    assert item.status == "writing" and "Waiting for the AI" in item.error
    assert daily_desk._due(db, 5, NOW + timedelta(hours=3)) == []  # not "stuck": its job is waiting
    assert api.post(f"/api/draft-jobs/{job['id']}/dismiss").status_code == 204
    db.expire_all()
    assert db.get(DeskItem, item.id).status == "older"  # back on the desk with Write draft
    assert db.get(DraftJob, job["id"]).status == "failed"


def test_write_an_older_item_on_request(api, db, fake, stored_page, ai_images, monkeypatch, sqlite_session_factory):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    item = _queued(db)
    item.status = "older"
    db.commit()
    r = api.post(f"/api/desk/items/{item.id}/write")
    assert r.status_code == 202, r.text
    job = api.get("/api/draft-jobs").json()[0]
    assert job["status"] == "done" and job["origin"] == "desk", job
    db.expire_all()
    item = db.get(DeskItem, item.id)
    assert item.status == "drafted" and item.article_id == job["article_id"]
    assert db.get(GeneratedArticle, item.article_id).p24_categories[0] == "Funding"


def test_review_sets_categories_and_uses_an_uploaded_or_generated_picture(api, db, fake, ai_images):
    gen = GeneratedArticle(headline="H", slug="h", body_md="b", status="draft", image_candidates=[])
    up = Upload(id="a" * 32, filename="p.jpg", content_type="image/jpeg", size=3, data=b"jpg")
    db.add_all([gen, up])
    db.commit()

    r = api.patch(f"/api/articles/{gen.id}", json={"p24_categories": ["virginia news", "Funding"]})
    assert r.status_code == 200 and r.json()["p24_categories"] == ["Virginia News", "Funding"]
    r = api.patch(f"/api/articles/{gen.id}", json={"p24_categories": ["Sports"]})
    assert r.status_code == 422 and "Sports" in r.json()["detail"]

    r = api.post(f"/api/articles/{gen.id}/images/upload", json={"upload_id": "a" * 32, "credit": "Photo: TEDCO"})
    assert r.status_code == 200, r.text
    assert r.json()["image_url"].endswith("/api/uploads/" + "a" * 32) and r.json()["image_credit"] == "Photo: TEDCO"

    r = api.post(f"/api/articles/{gen.id}/images/generate", json={"description": "Baltimore harbor at dawn"})
    assert r.status_code == 200, r.text
    first = r.json()["image_candidates"][0]
    assert first["ai_generated"] and r.json()["image_url"] == first["url"]
    assert len(r.json()["image_candidates"]) == 2


def test_generate_explains_when_ai_images_are_not_set_up(api, db, monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: False)
    gen = GeneratedArticle(headline="H", slug="h", body_md="b", status="draft")
    db.add(gen)
    db.commit()
    r = api.post(f"/api/articles/{gen.id}/images/generate", json={"description": "Harbor"})
    assert r.status_code == 503 and "CLOUDFLARE" in r.json()["detail"]


def test_settings_row_is_a_plain_boolean(db):
    daily_desk.set_free_sources(db, True)
    assert db.get(AppSetting, daily_desk.FREE_SOURCES_KEY).value is True


def test_a_website_story_without_a_photo_gets_photos_from_other_coverage(db, fake, stored_page, ai_images, monkeypatch):
    from app.config import get_settings
    from app.services import web_check

    monkeypatch.setattr(get_settings(), "desk_web_search", True)
    monkeypatch.setattr(daily_desk, "_quick_searches", lambda: ["bing_news"])
    asked = []
    monkeypatch.setattr(web_check, "check", lambda headline, *a, **k: asked.append(k.get("providers")) or {"pages": [
        {"url": "https://news.test/same", "outlet": "news.test", "verdict": "same", "image_url": "https://news.test/p.jpg"},
        {"url": "https://news.test/other", "outlet": "news.test", "verdict": "different", "image_url": "https://news.test/x.jpg"}]})
    item = _queued(db, image_url=None)
    daily_desk.step_write(db, [], limit=5)
    gen = db.get(GeneratedArticle, db.get(DeskItem, item.id).article_id)
    cov = [c for c in gen.image_candidates if c["provider"] == "coverage"]
    assert [c["url"] for c in cov] == ["https://news.test/p.jpg"] and asked == [["bing_news"]]  # never Google: a minute and credit
    assert gen.image_credit == "Potomac24"  # offered, not chosen: the card shows until the editor picks


# ---- a website story's first draft: the same story from other sources (DESK_COVERAGE_SEARCH) -----------------------
def _coverage_on(monkeypatch, pages, readable=("https://news.test/same",)):
    from app.config import get_settings
    from app.services import picked, web_check

    monkeypatch.setattr(get_settings(), "desk_coverage_search", True)
    asked = []

    def fake_check(headline, when=None, org_name=None, **k):
        asked.append({"headline": headline, **k})
        return {"pages": [dict(p) for p in pages], "same": sum(p["verdict"] == "same" for p in pages), "providers": ["apify_google", "bing_news"],
                "errors": {}, "query": headline, "checked_at": NOW.isoformat()}

    def store(db_, picks, via_apify=False):
        if picks[0].url not in readable:
            return [], [type("Skip", (), {"reason": "the site asks programs not to read this page"})()]
        src = db_.query(Source).first()
        raw = RawArticle(source_id=src.id, url=picks[0].url, title=picks[0].title or "Page", text=TEXT_A + " Other outlet detail.",
                         image_url="https://news.test/own.jpg", status="picked")
        db_.add(raw)
        db_.flush()
        return [raw], []

    monkeypatch.setattr(web_check, "check", fake_check)
    monkeypatch.setattr(picked, "store_picks", store)
    return asked


def test_a_website_story_is_written_from_the_same_story_on_other_sites(db, fake, stored_page, ai_images, monkeypatch):
    asked = _coverage_on(monkeypatch, [
        {"url": "https://news.test/same", "title": "Acme raises $5M", "outlet": "news.test", "verdict": "same", "words": 0.9,
         "image_url": "https://news.test/own.jpg"},
        {"url": "https://blocked.test/x", "title": "Acme raises $5M", "outlet": "blocked.test", "verdict": "unreadable", "hint": "same",
         "image_url": "https://blocked.test/photo.jpg"},
        {"url": "https://news.test/other", "title": "Acme hires", "outlet": "news.test", "verdict": "different", "image_url": "https://news.test/x.jpg"},
    ])
    item = _queued(db)
    stats = daily_desk.step_write(db, [], limit=5)
    assert stats["written"] == 1
    gen = db.get(GeneratedArticle, db.get(DeskItem, item.id).article_id)
    urls = sorted(s.url for s in gen.sources)
    assert urls == ["https://a.test/1", "https://news.test/same"]  # its own page + the same story elsewhere
    assert asked[0].get("providers") is None  # every search that is on, Google included
    wc = gen.fact_check["web_check"]
    assert [x["url"] for x in wc["added"]] == ["https://news.test/same"]
    photos = {c["url"]: c["provider"] for c in gen.image_candidates}
    assert photos.get("https://news.test/own.jpg") == "source"  # the added page's own photo
    assert photos.get("https://blocked.test/photo.jpg") == "coverage"  # a same-story page that blocks the app: photo only
    assert "https://news.test/x.jpg" not in photos  # another story's photo never comes in
    assert gen.image_url == "https://a.test/photo.jpg"  # the story's own photo stays chosen


def test_coverage_search_can_be_switched_off_and_skips_events(db, fake, stored_page, ai_images, monkeypatch):
    from app.config import get_settings

    asked = _coverage_on(monkeypatch, [])
    daily_desk.step_write(db, [], limit=5) if _queued(db, section="events", event_start=NOW + timedelta(days=3), url="https://a.test/ev") else None
    assert asked == []  # an event listing isn't searched
    monkeypatch.setattr(get_settings(), "desk_coverage_search", False)
    _queued(db, url="https://a.test/2")
    daily_desk.step_write(db, [], limit=5)
    assert asked == []


def test_a_failing_coverage_search_never_stops_the_draft(db, fake, stored_page, ai_images, monkeypatch):
    from app.services import web_check

    _coverage_on(monkeypatch, [])
    monkeypatch.setattr(web_check, "coverage", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("search down")))
    item = _queued(db)
    assert daily_desk.step_write(db, [], limit=5)["written"] == 1
    gen = db.get(GeneratedArticle, db.get(DeskItem, item.id).article_id)
    assert [s.url for s in gen.sources] == ["https://a.test/1"]


def test_stock_pictures_on_other_outlets_pages_are_not_offered():
    from app.services import web_check

    res = {"pages": [
        {"url": "https://a.test/1", "outlet": "a.test", "verdict": "same", "image_url": "https://a.test/wp-content/uploads/AdobeStock_2204.jpeg"},
        {"url": "https://b.test/1", "outlet": "b.test", "verdict": "maybe", "image_url": "https://media.gettyimages.com/id/1/photo.jpg"},
        {"url": "https://c.test/1", "outlet": "c.test", "verdict": "same", "image_url": "https://c.test/terrion-lab.jpg"}]}
    assert [c["url"] for c in web_check.coverage_photos(res)] == ["https://c.test/terrion-lab.jpg"]
