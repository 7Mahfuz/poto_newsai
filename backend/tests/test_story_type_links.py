"""Draft type badges (News / Event / Funding / Pitch competition), the links in source pages, key dates, and the
hourly stories from approved Funding / Pitch / Events cards."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine, text

from app.models import AppSetting, DeskItem, GeneratedArticle, GeneratedArticleSource, Opportunity, RawArticle, Source
from app.services import links, opportunity_story, story_type
from app.services.llm.router import LLMRouter

from tests.test_opportunity_story import FakeProvider, card, fake_llm, jobs_inline  # noqa: F401 - fixtures

TODAY = date.today()
PAGE = """<html><head><title>Grant</title></head><body>
<nav><a href="/">Home</a><a href="/about">About</a></nav>
<article><h1>County opens innovation grant</h1>
<p>""" + "The county will give grants to local startups this winter. " * 12 + """
Read <a href="https://county.example/report.pdf">the full report</a> or see
<a href="https://news.example/earlier-story">our earlier story</a>.</p>
<p>""" + "Applicants must be based in the county and have fewer than fifty staff. " * 6 + """
<a href="https://facebook.com/sharer/sharer.php?u=x">Share</a></p></article>
<aside><a class="btn" href="https://forms.example/grant-application">Apply now</a>
<a href="https://www.eventbrite.com/e/info-session-123">Info session tickets</a></aside>
<footer><a href="/privacy">Privacy</a></footer></body></html>"""


# ---- Links ---------------------------------------------------------------------------------------------------
def test_page_links_puts_apply_and_register_first_and_skips_menus_and_share_buttons():
    found = links.page_links(PAGE, "https://county.example/news/grant")
    by_url = {x["url"]: x["kind"] for x in found}
    assert by_url["https://forms.example/grant-application"] == "apply"
    assert by_url["https://www.eventbrite.com/e/info-session-123"] == "register"
    assert by_url["https://county.example/report.pdf"] == "link"
    assert by_url["https://news.example/earlier-story"] == "link"
    assert not any("sharer" in u or u.endswith("/privacy") or u.endswith("/about") for u in by_url)
    kinds = [x["kind"] for x in found]
    assert kinds.index("link") > max(kinds.index("apply"), kinds.index("register"))


def test_extracted_article_keeps_its_links_and_text_is_unchanged():
    from app.services.extract import extract_html

    doc = extract_html(PAGE, "https://county.example/news/grant")
    assert doc is not None
    assert "](" not in doc.text  # the text stays plain, no markdown links
    assert any(x["kind"] == "apply" for x in doc.links)


# ---- Types ---------------------------------------------------------------------------------------------------
def test_story_types():
    assert story_type.from_section("events", "Annual meetup") == "event"
    assert story_type.from_section("funding", "Startup raises $2 million") == "funding"
    assert story_type.from_section("events", "Spring Pitch Competition returns") == "pitch"
    assert story_type.from_section("news", "x", categories=["Pitch Competitions"]) == "pitch"
    assert story_type.from_cards({"event"}) == "event"
    assert story_type.from_cards({"pitch", "event"}) == "pitch"
    assert story_type.from_cards({"funding", "pitch"}) == "funding"
    assert story_type.guess("Startup raises $5 million seed round") == "funding"
    assert story_type.guess("Mayor opens new library") == "news"


def _draft(db, headline="A story", kind="news", url="https://org.example/story", links_=None, published=None):
    src = db.query(Source).first() or Source(name="Org", type="manual", url="https://org.example", active=False)
    db.add(src)
    db.flush()
    raw = RawArticle(source_id=src.id, url=url, title=headline, text="t" * 400, status="picked", links=links_,
                     published_at=published)
    gen = GeneratedArticle(headline=headline, slug="s", body_md="b", category="Business", story_type=kind, status="draft",
                           created_at=datetime.now(timezone.utc))
    db.add_all([raw, gen])
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=raw.id))
    db.commit()
    return gen


def test_queue_shows_type_apply_links_and_filters_by_type(api, db):
    _draft(db, "Grant opens", "funding", links_=[
        {"url": "https://forms.example/apply", "text": "Apply now", "kind": "apply"},
        {"url": "https://county.example/report", "text": "report", "kind": "link"},
    ])
    _draft(db, "Library opens", "news", url="https://org.example/library")
    out = api.get("/api/articles", params={"status": "draft"}).json()
    assert out["type_counts"] == {"funding": 1, "news": 1}
    grant = next(a for a in out["items"] if a["headline"] == "Grant opens")
    assert grant["story_type"] == "funding"
    assert grant["apply_links"] == [{"url": "https://forms.example/apply", "text": "Apply now", "kind": "apply"}]
    assert grant["link_count"] == 3  # the source page and the two links in it
    only = api.get("/api/articles", params={"status": "draft", "story_type": "funding"}).json()
    assert [a["headline"] for a in only["items"]] == ["Grant opens"]
    assert only["type_counts"] == {"funding": 1, "news": 1}  # the type filter doesn't hide the other counts


def test_editor_can_change_the_type(api, db):
    gen = _draft(db)
    r = api.patch(f"/api/articles/{gen.id}", json={"story_type": "event"})
    assert r.status_code == 200 and r.json()["story_type"] == "event"
    assert api.patch(f"/api/articles/{gen.id}", json={"story_type": "gossip"}).status_code == 422


def test_desk_event_draft_has_its_event_date(api, db):
    gen = _draft(db, "Founders breakfast", "event")
    start = datetime(2030, 3, 4, 14, 0, tzinfo=timezone.utc)
    db.add(DeskItem(url="https://org.example/ev", title="Founders breakfast", title_key="fb", org_name="Org",
                    section="events", event_start=start, status="drafted", article_id=gen.id, attempts=0))
    db.commit()
    detail = api.get(f"/api/articles/{gen.id}").json()
    assert detail["key_dates"][0]["label"] == "Event" and detail["key_dates"][0]["at"].startswith("2030-03-04T14:00")


def test_find_links_reads_the_source_pages_again(api, db, monkeypatch):
    from app.services import extract

    gen = _draft(db)
    monkeypatch.setattr(extract, "fetch_and_extract", lambda url, http, apify=False: extract.extract_html(PAGE, url))
    r = api.post(f"/api/articles/{gen.id}/links")
    assert r.status_code == 200, r.text
    assert any(x["kind"] == "apply" for x in r.json()["sources"][0]["links"])


# ---- Cards -> drafts -----------------------------------------------------------------------------------------
def test_card_draft_gets_its_type_links_and_dates(api, db, fake_llm, jobs_inline):  # noqa: F811
    o = card(db, "Spring Pitch Night", kind="pitch", days=10, event_date=TODAY + timedelta(days=20))
    assert api.post("/api/opportunities/write-story", json={"ids": [o.id]}).status_code == 202
    gen = db.query(GeneratedArticle).one()
    assert gen.story_type == "pitch"
    detail = api.get(f"/api/articles/{gen.id}").json()
    assert [d["label"] for d in detail["key_dates"]] == ["Apply by", "Pitch day"]
    assert [x["kind"] for x in detail["sources"][0]["links"]] == ["apply", "source"]
    queue = api.get("/api/articles").json()["items"][0]
    assert queue["apply_links"][0]["url"] == "https://tedco.example/apply"


def test_hourly_run_writes_each_approved_open_card_once(db, fake_llm, monkeypatch):  # noqa: F811
    from app.services import image_edit
    from app.services.llm import router

    monkeypatch.setattr(router, "get_router", lambda: LLMRouter({"gemini": fake_llm}, {}))
    monkeypatch.setattr(image_edit, "available", lambda: False)  # no real picture service in tests
    live = card(db, "Live Fund")
    card(db, "Waiting Fund", status="review")
    card(db, "Closed Fund", days=-2)
    errors: list = []
    stats = opportunity_story.step_cards(db, errors)
    assert stats["written"] == 1 and not errors
    gen = db.query(GeneratedArticle).one()
    assert gen.story_type == "funding"
    # The editor deletes the draft: the card is not written again.
    db.delete(gen)
    db.commit()
    assert opportunity_story.step_cards(db, errors)["written"] == 0
    assert live.id in db.get(AppSetting, opportunity_story.AUTO_KEY).value["done"]


# ---- Migration backfill --------------------------------------------------------------------------------------
def test_migration_gives_existing_drafts_a_type():
    from alembic import command

    from app.db import alembic_config

    engine = create_engine("sqlite://")
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0010_daily_desk")
        conn.execute(text("INSERT INTO generated_articles (id, headline, slug, body_md, category, status, created_at, updated_at) VALUES "
                          "(1, 'Startup raises $3 million seed round', 's', 'b', 'Business', 'draft', '2026-12-01', '2026-12-01'), "
                          "(2, 'Mayor opens library', 's', 'b', 'Business', 'draft', '2026-12-01', '2026-12-01'), "
                          "(3, 'Breakfast meetup', 's', 'b', 'Business', 'draft', '2026-12-01', '2026-12-01')"))
        conn.execute(text("INSERT INTO desk_items (url, title, title_key, org_name, section, status, attempts, article_id, found_at, updated_at) "
                          "VALUES ('https://x.example/e', 'Breakfast meetup', 'bm', 'Org', 'events', 'drafted', 0, 3, '2026-12-01', '2026-12-01')"))
        command.upgrade(cfg, "head")
        rows = dict(conn.execute(text("SELECT id, story_type FROM generated_articles")).all())
    assert rows == {1: "funding", 2: "news", 3: "event"}


def test_queue_hides_drafts_from_chosen_outlets(api, db):
    _draft(db, "Library opens", "news", url="https://org.example/library")
    _draft(db, "Founder mixer", "event", url="https://www.eventbrite.com/e/founder-mixer-1")
    card_src = opportunity_story.internal_source(db)
    raw = RawArticle(source_id=card_src.id, url=f"{opportunity_story.card_url_prefix(7)}x", title="Demo night",
                     text="Demo night. Apply at: https://www.EventBrite.com/e/demo-night-2", status="picked")
    gen = GeneratedArticle(headline="Demo night", slug="d", body_md="b", category="Business", story_type="event",
                           status="draft", created_at=datetime.now(timezone.utc))
    db.add_all([raw, gen])
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=raw.id))
    db.commit()

    everything = api.get("/api/articles").json()
    assert everything["total"] == 3 and everything["hidden_counts"] == {}
    assert everything["source_counts"] == {"Org": 2, opportunity_story.INTERNAL_SOURCE_NAME: 1}
    out = api.get("/api/articles", params={"hide": ["eventbrite"]}).json()
    assert [a["headline"] for a in out["items"]] == ["Library opens"]
    assert out["hidden_counts"] == {"eventbrite": 2}
    assert out["counts"] == {"draft": 1} and out["type_counts"] == {"news": 1}
    by_name = api.get("/api/articles", params={"hide": ["org"]}).json()
    assert [a["headline"] for a in by_name["items"]] == ["Demo night"]
