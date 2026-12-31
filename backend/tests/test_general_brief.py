"""General News: the client's brief of 2026-12-30 (what fits, the order, repeats) and the Regional brief (A-F)."""

import io
from datetime import date, timedelta

import pytest

from app.models import DeskItem, Opportunity
from app.services import daily_desk, general_brief, general_news
from app.services.llm import router as llm
from tests.test_daily_desk import NOW


def _item(db, n, title, *, hours=2, region="MD", summary=None, status="older", **kw):
    d = DeskItem(url=f"https://o.test/{n}", title=title, title_key=daily_desk.title_key(title), summary=summary, org_id="general-x",
                 org_name="Outlet", stream="general", region=region, channel="news", section="news", status=status,
                 published_at=NOW - timedelta(hours=hours), found_at=NOW, **kw)
    db.add(d)
    db.commit()
    return d


class FakeRouter:
    """answers: {task: [answer, ...]} (the last one repeats); an answer may be a function of the user text."""

    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def complete_json(self, task, system, user):
        self.asked.append((task, system, user))
        left = self.answers.get(task)
        if not left:
            raise llm.LLMError("no AI")
        a = left.pop(0) if len(left) > 1 else left[0]
        return (a(user) if callable(a) else a), "fake"


@pytest.fixture
def ai(monkeypatch):
    def use(**answers):
        r = FakeRouter(**answers)
        monkeypatch.setattr(llm, "get_router", lambda: r)
        return r
    return use


def _fit(n, **kw):
    return {"n": n, "fit": True, "topic": "startups", "region": "MD", "score": 3, "same_as": None, "why": "ok", **kw}


def test_sources_cover_the_brief():
    groups = {(o["region"], o["group"]) for o in general_news.outlets()}
    assert {r for r, g in groups if g == "university"} == {"MD", "VA", "PA"}  # DC's universities refuse the app: searches
    assert {r for r, g in groups if g == "search"} == set(general_news.REGIONS)
    assert {"news", "business", "government", "funding"} <= {g for _, g in groups}
    names = " ".join(o["name"] for o in general_news.outlets())
    for uni in ("University of Maryland", "Johns Hopkins", "George Mason", "Georgetown", "Howard", "Virginia Tech", "University of Virginia",
                "Carnegie Mellon", "Penn State", "University of Pennsylvania", "Drexel", "George Washington"):
        assert uni in names, uni
    assert len({o["url"] for o in general_news.outlets()}) == len(general_news.outlets())
    channel = {o["kind"]: o["feeds"][0]["channel"] for o in general_news.organizations()}
    assert channel["search"] == "mentions" and channel["news"] == "news"


def test_only_what_fits_the_brief_is_kept(db, ai):
    crime = _item(db, 1, "Man arrested after Baltimore shooting")
    startup = _item(db, 2, "Baltimore startup raises $5M")
    zoo = _item(db, 3, "Zoo names baby panda")
    far = _item(db, 4, "Ohio company expands")
    r = ai(general_check=[{"items": [_fit(1, topic="funding", region="VA", score=9), {"n": 2, "fit": False, "why": "animals"},
                                     _fit(3, region="none"), {"n": 99, "fit": True}, "junk"]}])
    assert [d.id for d in general_news.keep_relevant(db, [crime, startup, zoo, far])] == [startup.id]
    assert startup.region == "VA" and general_news.score_of(startup) == 5 and general_news.topic_of(startup) == "funding"
    assert crime.status == zoo.status == far.status == "skipped" and "animals" in zoo.error
    assert "arrested" not in r.asked[0][2]  # plain crime costs no AI
    general_news.keep_relevant(db, [crime, startup, zoo, far])
    assert len(r.asked) == 1  # judged once


def test_business_crime_words_still_reach_the_ai(db, ai):
    d = _item(db, 1, "Startup founder killed the pitch: storm-forecast company raises $2M")
    ai(general_check=[{"items": [_fit(1)]}])
    assert general_news.keep_relevant(db, [d]) == [d]


def test_without_ai_only_business_words_are_kept_and_judged_later(db, ai):
    a, b = _item(db, 1, "University spin-off opens lab"), _item(db, 2, "Bridge closed for repairs")
    ai()
    assert general_news.keep_relevant(db, [a, b]) == [a]
    assert b.status == "older" and general_news.CHECK_KEY not in (b.extra or {})


def test_the_same_story_is_kept_once(db, ai):
    from app.models import GeneratedArticle

    gen = GeneratedArticle(headline="h", slug="h", body_md="b", status="draft")
    db.add(gen)
    db.flush()
    old = _item(db, 1, "Acme gets $5M", status="drafted", article_id=gen.id)
    a, b, c = _item(db, 2, "Beta opens in Reston"), _item(db, 3, "Beta's new Reston office"), _item(db, 4, "Acme lands five million")
    ai(general_check=[{"items": [_fit(1, same_as="2"), _fit(2, same_as="1"), _fit(3, same_as="K1")]}])
    assert general_news.keep_relevant(db, [a, b, c]) == [a]  # "same as a later one" is ignored
    assert b.status == "duplicate" and b.extra["merged_into"] == a.id
    assert c.status == "duplicate" and c.extra["merged_into"] == old.id


def test_repeats_across_batches_are_merged_and_likely_items_go_first(db, ai, monkeypatch):
    monkeypatch.setattr(general_news, "CHECK_BATCH", 1)
    zoo = _item(db, 1, "Penguin parade")
    zoo.org_id = "general-wtop"  # a radio station's item without business words
    a, b = _item(db, 2, "Acme raises $5M"), _item(db, 3, "Startup Acme lands $5M")
    r = ai(general_check=[{"items": [_fit(1, score=3)]}, {"items": [_fit(1, score=5)]}, {"same": [[1, 2, 9], ["x"], 4]}])
    late = _item(db, 4, "Startup nobody judged yet")
    assert general_news.keep_relevant(db, [zoo, a, b, late], limit=2) == [b]  # the AI answered: the rest waits for it
    assert a.status == "duplicate" and a.extra["merged_into"] == b.id
    assert not any("Penguin" in user for _, _, user in r.asked) and zoo.status == "older"  # over the limit: judged next time


def test_automatic_checks_never_reach_paid_claude(db, ai):
    from app.services import claude

    seen = []
    ai(general_check=[lambda user: seen.append(claude._free_only.get()) or {"items": []}])
    with claude.free_ai_only():
        general_news.keep_relevant(db, [_item(db, 1, "Startup one")])
    general_news.keep_relevant(db, [_item(db, 2, "Startup two")])
    assert seen == [True, False]  # asked in other threads, the rule still holds


def test_last_24_hours_first_then_importance():
    def d(hours, score):
        return DeskItem(title="t", published_at=NOW - timedelta(hours=hours), extra={general_news.CHECK_KEY: {"fit": True, "score": score}})
    old_big, new_small, new_big = d(40, 5), d(3, 2), d(20, 4)
    assert general_news.ranked([old_big, new_small, new_big], NOW) == [new_big, new_small, old_big]


def test_room_left_goes_to_important_stories_of_the_week(db, ai):
    today = _item(db, 1, "Startup one")
    big, small = _item(db, 2, "Startup two", hours=80), _item(db, 3, "Startup three", hours=90)
    _item(db, 4, "Startup four", hours=24 * 20)
    ai(general_check=[{"items": [_fit(1)]}, {"items": [_fit(1, score=5), _fit(2, score=2)]}])
    start, end = NOW - timedelta(hours=30), NOW + timedelta(hours=1)
    got, stats = general_news.choose(db, [today], start, end, 15)
    assert got == [today, big] and stats["from_week"] == 1 and small.status == "older"
    assert general_news.choose(db, [today], start, end, 1)[0] == [today]  # no room
    assert general_news.choose(db, [today], start, NOW - timedelta(hours=1), 15)[0] == [today]  # earlier days: only those


def test_get_news_writes_only_what_fits(db, ai, monkeypatch):
    from app.services import draft_jobs

    fit, off = _item(db, 1, "Startup one", hours=0), _item(db, 2, "Pie contest", hours=0)
    ai(general_check=[lambda user: {"items": [_fit(n) if "Startup" in line else {"n": n, "fit": False, "why": "food"}
                                              for n, line in enumerate(user.split("ITEMS:\n")[1].split("\n"), 1)]}])
    monkeypatch.setattr(daily_desk, "step_scan_general", lambda *a, **k: {"found": 2, "new": 2, "orgs": 1})
    made = []
    monkeypatch.setattr(draft_jobs, "create", lambda db, req, title: made.append(title))
    day = daily_desk.eastern_day(NOW)
    daily_desk.begin_refresh(db, day - timedelta(days=1), day, "new", "general")
    state = daily_desk.run_refresh(db, day - timedelta(days=1), day, "new", stream="general")
    assert made == ["Startup one"] and state["status"] == "done"
    assert state["stats"]["off_topic"] == 1 and state["stats"]["writing"] == 1 and off.status == "skipped" and fit.status == "writing"


def test_figures_the_source_does_not_have_are_flagged():
    src = "The company raised $1,500,000 and will hire 40 people, up 2.5% from 2025."
    assert general_brief.unsupported_numbers("It raised $1500000, hiring 40, up 2.5%.", src) == []
    assert general_brief.unsupported_numbers("It raised $15 million and hired 400.", src) == ["15", "400"]


def _opp(db, kind, title, **kw):
    o = Opportunity(kind=kind, title=title, **{"status": "review", "region": "MD", "source_url": f"https://e.test/{title}", **kw})
    db.add(o)
    db.commit()
    return o


def test_events_and_funding_are_the_open_ones_in_the_region(db):
    today = date(2027, 1, 5)
    _opp(db, "event", "Soon", event_date=date(2027, 1, 9))
    _opp(db, "event", "Over", event_date=date(2027, 1, 2))
    _opp(db, "event", "Far", event_date=date(2027, 6, 2))
    _opp(db, "event", "Hidden", event_date=date(2027, 1, 9), status="hidden")
    _opp(db, "event", "Nowhere", event_date=date(2027, 1, 9), region=None)
    _opp(db, "funding", "No deadline", region="National")
    _opp(db, "pitch", "Closes first", deadline=date(2027, 1, 20), status="approved")
    _opp(db, "funding", "Closed", deadline=date(2027, 1, 1))
    events, money = general_brief.listed(db, today)
    assert [e["title"] for e in events] == ["Soon"] and events[0]["venue"] is None and events[0]["time"] is None
    assert [m["title"] for m in money] == ["Closes first", "No deadline"] and money[0]["approved"] is True


@pytest.fixture
def brief_ready(db, ai, monkeypatch):
    _item(db, 1, "Acme raises $5M", hours=1)
    _item(db, 2, "Penn State spin-off opens lab", hours=2, region="PA")
    _item(db, 3, "Jane Doe named CEO of Beta", hours=3, region="VA")
    monkeypatch.setattr(daily_desk, "step_scan_general", lambda *a, **k: {"orgs": 94})
    monkeypatch.setattr(general_brief, "_read", lambda url: "Acme of Baltimore raised $5 million, said Ann Lee, its founder. " * 8 if url.endswith("/1") else None)
    return ai(
        general_check=[{"items": [_fit(1, topic="funding", score=5), _fit(2, topic="university", region="PA"), _fit(3, topic="leaders", region="VA")]}],
        general_brief=[
            {"stories": [{"n": 1, "summary": "Acme raised $5 million and 77 jobs.", "why": "Local money.", "location": "Baltimore, Maryland", "confirmed": True,
                          "people": [{"name": "Ann Lee", "role": "founder"}, {"name": "Made Up", "role": "CEO"}]}]},
            {"leads": [{"angle": "Who funds Baltimore?", "why": "w", "interviews": ["Ann Lee"], "questions": ["How?"], "stories": [1, 50]},
                       {"angle": "Based on nothing", "stories": []}]},
        ])


def _run(db):
    day = daily_desk.eastern_day(NOW)
    general_brief.begin(db, day - timedelta(days=1), day)
    return general_brief.run(db)


def test_the_brief_has_the_six_sections(db, brief_ready):
    state = _run(db)
    assert state["status"] == "done", state["error"]
    s = state["brief"]["sections"]
    assert list(s) == ["top", "university", "leaders", "events", "opportunities", "leads"]
    acme = s["top"][0]
    assert acme["url"] == "https://o.test/1" and acme["source"] == "Outlet" and acme["location"] == "Baltimore, Maryland"
    assert acme["check"] == ["77"] and [p["name"] for p in acme["people"]] == ["Ann Lee"]
    assert s["university"][0]["ai"] is False and s["university"][0]["why"] is None and s["leaders"][0]["short_source"]  # not invented
    assert state["brief"]["stats"]["not_summarized"] == 2
    assert [x["angle"] for x in s["leads"]] == ["Who funds Baltimore?"] and s["leads"][0]["stories"] == [acme["id"]]

    from docx import Document

    text = "\n".join(p.text for p in Document(io.BytesIO(general_brief.docx(state["brief"]))).paragraphs)
    for title in general_brief.SECTIONS.values():
        assert title in text
    assert "https://o.test/1" in text and "77" in text


def test_older_stories_from_earlier_briefs_are_left_out(db, ai):
    old, new = _item(db, 1, "Startup old", hours=50), _item(db, 2, "Startup new", hours=1)
    ai(general_check=[{"items": [_fit(1), _fit(2)]}])
    today = daily_desk.eastern_day(NOW).isoformat()
    window = (NOW - timedelta(days=5), NOW + timedelta(hours=1))
    covered = {str(old.id): "2026-01-01", str(new.id): "2026-01-01"}
    got, stats = general_brief.pick(db, *window, covered, today)
    assert got == [new] and stats["in_earlier_briefs"] == 1
    assert set(general_brief.pick(db, *window, {str(old.id): today}, today)[0]) == {old, new}  # made again the same day


def test_brief_api(api, db, monkeypatch):
    from app.api import general_brief as route

    monkeypatch.setattr(route, "_thread", lambda: None)
    day = daily_desk.eastern_day(NOW)
    assert api.get("/api/general/brief").json() is None
    assert api.get("/api/general/brief/docx").status_code == 404
    long_ago = (day - timedelta(days=40)).isoformat()
    assert api.post("/api/general/brief", json={"date_from": long_ago, "date_to": day.isoformat()}).status_code == 422
    body = {"date_from": day.isoformat(), "date_to": day.isoformat()}
    r = api.post("/api/general/brief", json=body)
    assert r.status_code == 202 and r.json()["status"] == "running" and "covered" not in r.json()
    assert api.post("/api/general/brief", json=body).status_code == 409
    assert api.post("/api/desk/refresh", json={**body, "stream": "general"}).status_code == 409  # same websites
