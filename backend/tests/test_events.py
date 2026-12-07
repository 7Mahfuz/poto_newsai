"""Events page: event times, listings screened by the AI, the event page reader and event stories."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.models import Opportunity
from app.services import event_finder
from app.services import opportunities as svc
from app.services import opportunity_story
from app.services.fetch.calendar import parse_ics
from app.services.fetch.events import parse_events
from app.services.fetch.rss import FeedItem
from app.services.llm.router import LLMRouter
from app.services.sources import FetchResult

TODAY = date.today()


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


class FakeLLM:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self, answer):
        self.answer = answer
        self.calls: list[str] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append(user)
        return json.dumps(self.answer(user))


def use_ai(monkeypatch, answer):
    fake = FakeLLM(answer)
    router = lambda: LLMRouter({"gemini": fake}, {})  # noqa: E731
    monkeypatch.setattr(svc, "get_router", router)
    monkeypatch.setattr(event_finder, "get_router", router)
    return fake


# ---- times and dates ---------------------------------------------------------------------------------------


def test_times_are_shown_in_eastern_time():
    # Meetup gives UTC: 23:00Z in December is 6 PM in Baltimore, and 00:00Z is 7 PM the evening before.
    assert event_finder.day_and_time(datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc), False) == (date(2026, 12, 9), "6:00 PM")
    assert event_finder.day_and_time(datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc), False) == (date(2026, 12, 10), "7:00 PM")
    # An all-day listing (a date with no time) keeps its day and has no time.
    assert event_finder.day_and_time(datetime(2026, 12, 12, tzinfo=timezone.utc), True) == (date(2026, 12, 12), None)


def test_event_page_marks_all_day_and_keeps_organizer_and_place():
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [
            {"@type": "ListItem", "item": {
                "@type": "BusinessEvent", "name": "Founders Breakfast", "url": "https://ev.example/1", "startDate": day(5).isoformat(),
                "organizer": {"name": "Baltimore Founders"}, "description": "Coffee and intros.",
                "location": {"@type": "Place", "name": "The Hatch", "address": {"addressLocality": "Baltimore", "addressRegion": "MD"}},
            }},
            {"@type": "ListItem", "item": {
                "@type": "Event", "name": "Tech Night", "url": "https://ev.example/2", "startDate": f"{day(6).isoformat()}T23:00:00Z",
            }},
        ],
    }
    items = parse_events(f'<script type="application/ld+json">{json.dumps(ld)}</script>', regions=None)
    first, second = items
    assert first.extra["event_all_day"] is True and second.extra["event_all_day"] is False
    assert first.extra["event_organizer"] == "Baltimore Founders"
    assert first.extra["event_location"] == "The Hatch, Baltimore, MD"
    assert first.extra["event_description"] == "Coffee and intros."


def test_calendar_marks_all_day_events():
    d = day(3).strftime("%Y%m%d")
    ics = (
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Expo\nDTSTART;VALUE=DATE:" + d + "\nLOCATION:Baltimore, MD\nEND:VEVENT\n"
        "BEGIN:VEVENT\nSUMMARY:Mixer\nDTSTART;TZID=America/New_York:" + d + "T180000\nLOCATION:Arlington, VA\nEND:VEVENT\nEND:VCALENDAR\n"
    )
    by_title = {i.title: i for i in parse_ics(ics, "https://cal.example/x.ics")}
    assert by_title["Expo"].extra["event_all_day"] is True
    assert by_title["Mixer"].extra["event_all_day"] is False


def test_an_event_is_over_after_its_day_not_its_registration_deadline():
    o = {"kind": "event", "deadline": day(-2), "event_date": day(3)}
    assert svc.closes_on(o) == day(3) and not svc.is_closed(o)
    assert svc.is_closed({"kind": "event", "deadline": None, "event_date": day(-1)})
    # Funding and pitch keep using the deadline first.
    assert svc.closes_on({"kind": "pitch", "deadline": day(-2), "event_date": day(3)}) == day(-2)


def test_event_answers_are_cleaned_as_events():
    f = svc.clean_fields({"is_event": True, "kind": "pitch", "title": "Mixer", "event_time": " 6:00 PM - 8:00 PM ", "amount": "Free"}, "event")
    assert f["kind"] == "event" and f["event_time"] == "6:00 PM - 8:00 PM" and f["amount"] == "Free"
    assert svc.is_real({"is_event": True}) and svc.is_real({"is_opportunity": True}) and not svc.is_real({"is_event": False})


# ---- search ------------------------------------------------------------------------------------------------


def _start(n: int, hour_utc: int = 23) -> str:
    return datetime.combine(day(n), datetime.min.time(), tzinfo=timezone.utc).replace(hour=hour_utc).isoformat()


LISTING = [
    FeedItem(url="https://meetup.example/founders", title="Founders Breakfast", summary="When: soon",
             extra={"event_start": _start(4), "event_region": "MD", "event_location": "The Hatch, Baltimore, MD",
                    "event_organizer": "Baltimore Founders", "event_description": "Coffee and intros for founders."}),
    FeedItem(url="https://meetup.example/passive", title="Passive Income For Life", summary="Get rich",
             extra={"event_start": _start(5), "event_region": "MD"}),
    FeedItem(url="https://meetup.example/old", title="Last week's mixer", extra={"event_start": _start(-7), "event_region": "MD"}),
    FeedItem(url="https://org.example/events/workshop", title="Grant writing workshop", summary="An event page without a date"),
]


def _ai(user: str) -> dict:
    if user.startswith("EVENTS:"):
        items = json.loads(user.split("\n", 1)[1])
        return {"decisions": [{"id": e["id"], "keep": "Passive" not in e["title"], "reason": "-"} for e in items]}
    if "org.example/events/workshop" in user:
        return {"is_event": True, "kind": "event", "title": "Grant writing workshop", "organizer": "Org", "event_date": day(10).isoformat(),
                "event_time": "10:00 AM", "amount": "Free", "region": "MD", "apply_url": "https://org.example/register"}
    return {"is_event": False, "title": "-", "reason": "Not an event."}


@pytest.fixture
def listings(monkeypatch):
    monkeypatch.setattr(event_finder, "event_feeds", lambda db: [{"label": "Meetup: Baltimore tech", "type": "events", "url": "https://meetup.example/find"}])
    monkeypatch.setattr(event_finder, "fetch_source", lambda **kw: FetchResult(list(LISTING), "events", kw["url"]))
    monkeypatch.setattr(svc, "search_candidates", lambda kind, http: ([], []))
    monkeypatch.setattr(svc, "read_page", lambda url, http=None: (_ for _ in ()).throw(svc.PageUnreadable("blocked")))


def test_search_screens_listed_events_and_reads_undated_pages(api, db, listings, monkeypatch):
    fake = use_ai(monkeypatch, _ai)
    r = api.post("/api/opportunities/discover", json={"kind": "event"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(o["title"] for o in body["added"]) == ["Founders Breakfast", "Grant writing workshop"]
    assert body["from_listings"] == 1 and body["not_opportunities"] == 1  # the passive-income seminar
    assert all(o["kind"] == "event" and o["status"] == "review" for o in body["added"])

    breakfast = db.query(Opportunity).filter_by(title="Founders Breakfast").one()
    assert breakfast.event_date == day(4) and breakfast.event_time == "6:00 PM"
    assert breakfast.organizer == "Baltimore Founders" and breakfast.region == "MD"
    assert breakfast.apply_url == "https://meetup.example/founders" and breakfast.summary == "Coffee and intros for founders."
    workshop = db.query(Opportunity).filter_by(title="Grant writing workshop").one()
    assert workshop.event_time == "10:00 AM" and workshop.amount == "Free"
    assert not any("Last week" in c for c in fake.calls)  # past events are never sent to the AI

    # A second search asks the AI nothing: kept and dropped events are both remembered.
    fake.calls.clear()
    again = api.post("/api/opportunities/discover", json={"kind": "event"}).json()
    assert again["added"] == [] and fake.calls == []


def test_platform_events_outside_the_region_and_repeats_are_left_out(api, db, monkeypatch):
    items = [
        FeedItem(url="https://meetup.example/boston", title="Boston Python office hour", extra={"event_start": _start(3)}),  # online, no region
        FeedItem(url="https://meetup.example/ny", title="NY mixer", extra={"event_start": _start(3), "event_region": "NY"}),
        FeedItem(url="https://meetup.example/pm-1", title="PitchMasters Pitch Prep Workshop - December", extra={"event_start": _start(9), "event_region": "MD"}),
        FeedItem(url="https://meetup.example/pm-2", title="PitchMasters Pitch Prep Workshop", extra={"event_start": _start(9), "event_region": "MD"}),
    ]
    monkeypatch.setattr(event_finder, "event_feeds", lambda db: [{"label": "Meetup", "type": "events", "url": "https://meetup.example/find"}])
    monkeypatch.setattr(event_finder, "fetch_source", lambda **kw: FetchResult(list(items), "events", kw["url"]))
    monkeypatch.setattr(svc, "search_candidates", lambda kind, http: ([], []))
    fake = use_ai(monkeypatch, _ai)
    body = api.post("/api/opportunities/discover", json={"kind": "event"}).json()
    assert [o["title"] for o in body["added"]] == ["PitchMasters Pitch Prep Workshop - December"]
    assert body["already_known"] == 1
    assert not any("Boston" in c or "NY mixer" in c for c in fake.calls)


def test_an_organizations_own_feed_keeps_events_without_a_region():
    feed = {"label": "Innovation Maryland events", "type": "events", "url": "https://im.example/events", "org_name": "Innovation Maryland, Inc"}
    item = FeedItem(url="https://im.example/e/1", title="Workshop", extra={"event_start": _start(3)})
    import app.services.event_finder as ef

    orig = ef.fetch_source
    try:
        ef.fetch_source = lambda **kw: FetchResult([item], "events", kw["url"])
        events, _, _ = ef.read_listings([feed], None)
    finally:
        ef.fetch_source = orig
    assert events[0].local is True


def test_an_undated_page_is_not_saved_as_an_event(api, db, monkeypatch):
    monkeypatch.setattr(event_finder, "event_feeds", lambda db: [])
    page = svc.Candidate(url="https://org.example/insights", title="Investor Insights", summary="A talk")
    monkeypatch.setattr(svc, "search_candidates", lambda kind, http: ([page], []))
    monkeypatch.setattr(svc, "read_page", lambda url, http=None: (_ for _ in ()).throw(svc.PageUnreadable("blocked")))
    use_ai(monkeypatch, lambda user: {"is_event": True, "kind": "event", "title": "Investor Insights", "event_date": None})
    body = api.post("/api/opportunities/discover", json={"kind": "event"}).json()
    assert body["added"] == [] and body["not_opportunities"] == 1
    assert "https://org.example/insights" in svc.load_seen(db)


def test_unscreened_events_wait_when_the_ai_is_down(api, db, listings, monkeypatch):
    class Down:
        name = "gemini"

        def available(self):
            return True

        def complete(self, *a, **k):
            raise RuntimeError("boom")

    router = lambda: LLMRouter({"gemini": Down()}, {})  # noqa: E731
    monkeypatch.setattr(svc, "get_router", router)
    monkeypatch.setattr(event_finder, "get_router", router)
    r = api.post("/api/opportunities/discover", json={"kind": "event"})
    assert r.status_code == 503
    assert db.query(Opportunity).count() == 0
    assert svc.load_seen(db) == []  # nothing ruled out: everything is tried again next time


def test_a_broken_listing_is_reported_in_plain_words(db, monkeypatch):
    import httpx

    def boom(**kw):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(event_finder, "fetch_source", boom)
    events, pages, errors = event_finder.read_listings([{"label": "Eventbrite: Bethesda business", "type": "events", "url": "https://x.example"}], None)
    assert events == [] and pages == []
    assert errors == ["1 of 1 event listings couldn't be read this time: Eventbrite: Bethesda business took too long to answer."]


def test_event_feeds_come_from_the_potomac24_list_then_the_extras(db):
    feeds = event_finder.event_feeds(db)
    urls = [f["url"] for f in feeds]
    assert "https://www.eventbrite.com/d/md--baltimore/business--events/" in urls  # from the Potomac24 list
    assert urls[-len(event_finder.EXTRA_FEEDS):] == [f["url"] for f in event_finder.EXTRA_FEEDS]
    assert len(urls) == len(set(urls))


# ---- API and stories ---------------------------------------------------------------------------------------


def test_events_are_listed_soonest_first_with_their_time(api):
    for title, n in (("Later", 20), ("Sooner", 2), ("Past", -3)):
        r = api.post("/api/opportunities", json={"kind": "event", "title": title, "event_date": day(n).isoformat(), "event_time": "6:00 PM"})
        assert r.status_code == 201, r.text
    body = api.get("/api/opportunities", params={"kind": "event"}).json()
    assert [o["title"] for o in body["items"]] == ["Sooner", "Later", "Past"]
    assert body["items"][0]["event_time"] == "6:00 PM" and body["items"][2]["is_closed"]
    assert api.get("/api/opportunities", params={"kind": "funding"}).json()["items"] == []


def test_event_story_uses_the_event_writer_and_event_facts():
    o = Opportunity(kind="event", status="approved", title="Founders Breakfast", organizer="Baltimore Founders", event_date=date(2027, 1, 5),
                    event_time="8:00 AM", location="The Hatch, Baltimore", amount="Free", apply_url="https://ev.example/register")
    lines = opportunity_story.fact_lines(o)
    assert lines[0] == '"Founders Breakfast" is an upcoming event run by Baltimore Founders.'
    assert "It takes place on January 5, 2027, starting at 8:00 AM." in lines
    assert "Cost to attend: Free." in lines and "Register at: https://ev.example/register" in lines
    assert opportunity_story.writer_prompt_for({"event"}) == "event_writer"
    assert opportunity_story.writer_prompt_for({"pitch"}) == "opportunity_writer"
    assert "upcoming events" in opportunity_story.roundup_note(3, {"event"}, None)


def test_a_past_event_cannot_be_written_up(db):
    o = Opportunity(kind="event", status="approved", title="Old mixer", event_date=day(-1))
    db.add(o)
    db.commit()
    with pytest.raises(opportunity_story.StoryError, match="already over"):
        opportunity_story.load_cards(db, [o.id])
