"""Funding programs and pitch competitions: cleaning AI answers, the API, preview from a link and search."""

import json
from datetime import date, datetime, timezone

import pytest

from app.models import Opportunity, RawArticle, Source
from app.services import opportunities as svc
from app.services.llm.router import LLMRouter

TODAY = date.today()


class FakeLLM:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self, answer):
        self.answer = answer  # user prompt -> dict
        self.calls: list[str] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append(user)
        return json.dumps(self.answer(user))


def use_ai(monkeypatch, answer):
    fake = FakeLLM(answer)
    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    return fake


def future(days=30) -> str:
    return date.fromordinal(TODAY.toordinal() + days).isoformat()


def past(days=10) -> str:
    return date.fromordinal(TODAY.toordinal() - days).isoformat()


# ---- cleaning ---------------------------------------------------------------------------------------------


def test_clean_fields_never_keeps_junk():
    f = svc.clean_fields(
        {
            "kind": "pitch",
            "title": "  Baltimore   Pitch Night ",
            "organizer": "null",
            "amount": "Not stated",
            "deadline": "2027-02-01",
            "event_date": "next spring",
            "region": "Maryland (MD) and DC",
            "apply_url": "javascript:alert(1)",
        }
    )
    assert f["kind"] == "pitch"
    assert f["title"] == "Baltimore Pitch Night"
    assert f["organizer"] is None and f["amount"] is None
    assert f["deadline"] == date(2027, 2, 1) and f["event_date"] is None
    assert f["region"] == "MD, DC"
    assert f["apply_url"] is None


def test_region_national_and_unknown():
    assert svc.clean_region("Open nationwide") == "National"
    assert svc.clean_region("Texas") is None
    assert svc.clean_region(None) is None


def test_kind_falls_back_to_the_hint():
    assert svc.clean_fields({"kind": "nonsense", "title": "x"}, "pitch")["kind"] == "pitch"
    assert svc.clean_fields({"title": "x"})["kind"] == "funding"


def test_closed_uses_deadline_then_event_day():
    assert svc.is_closed({"deadline": date(2020, 1, 1), "event_date": None})
    assert not svc.is_closed({"deadline": None, "event_date": None})  # no date: treat as open
    assert svc.is_closed({"deadline": None, "event_date": date(2020, 1, 1)})
    assert not svc.is_closed({"deadline": date(2999, 1, 1), "event_date": date(2020, 1, 1)})


def test_apply_links_are_found_and_absolute():
    html = """<a href="/about">About us</a>
      <a href="/apply-now">Apply now</a>
      <a href="https://www.eventbrite.com/e/pitch-123">Tickets</a>
      <a href="mailto:a@b.c">Apply by email</a>
      <a href="https://forms.gle/abc">Here</a>
      <a href="/local-assistance/find/?type=Women%27s%20Business%20Center">Connecticut</a>
      <a href="/business-centers">Find a business center</a>"""
    links = svc.apply_links(html, "https://tedco.example/funds/builder")
    assert [u for _, u in links] == [
        "https://tedco.example/apply-now",
        "https://www.eventbrite.com/e/pitch-123",
        "https://forms.gle/abc",
    ]


# ---- API: add, list, edit, delete --------------------------------------------------------------------------


def _new(api, **kw):
    body = {"kind": "funding", "title": "Builder Fund", **kw}
    r = api.post("/api/opportunities", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_list_and_sort(api):
    later = _new(api, title="Later", deadline=future(60))
    soon = _new(api, title="Soon", deadline=future(3))
    undated = _new(api, title="No date")
    closed = _new(api, title="Closed", deadline=past())
    _new(api, title="A pitch", kind="pitch")
    hidden = _new(api, title="Hidden one", status="hidden")

    r = api.get("/api/opportunities", params={"kind": "funding"}).json()
    titles = [i["title"] for i in r["items"]]
    # open ones by closing day (no date after dated ones), closed ones last
    assert titles.index("Soon") < titles.index("Later") < titles.index("No date") < titles.index("Closed")
    assert "A pitch" not in titles
    assert r["counts"] == {"review": 0, "approved": 4, "hidden": 1}  # the pitch counts on its own page
    by_id = {i["id"]: i for i in r["items"]}
    assert by_id[closed["id"]]["is_closed"] is True
    assert by_id[soon["id"]]["closes_on"] == future(3)
    assert by_id[undated["id"]]["is_closed"] is False
    assert later["status"] == "approved" and hidden["status"] == "hidden"


def test_same_link_cannot_be_saved_twice(api):
    _new(api, source_url="https://tedco.example/builder")
    r = api.post("/api/opportunities", json={"kind": "funding", "title": "Again", "source_url": "https://tedco.example/builder"})
    assert r.status_code == 409
    assert "already saved" in r.json()["detail"]


def test_bad_links_are_refused_with_a_readable_message(api):
    r = api.post("/api/opportunities", json={"kind": "funding", "title": "X", "apply_url": "tedco.com/apply"})
    assert r.status_code == 422
    assert "http" in r.text


def test_edit_status_and_clear_fields(api):
    o = _new(api, amount="$5,000", status="review")
    r = api.patch(f"/api/opportunities/{o['id']}", json={"status": "approved", "amount": "  ", "region": "MD"})
    body = r.json()
    assert body["status"] == "approved" and body["amount"] is None and body["region"] == "MD"
    assert api.patch(f"/api/opportunities/{o['id']}", json={"title": " "}).status_code == 422
    assert api.patch("/api/opportunities/9999", json={"status": "hidden"}).status_code == 404


def test_delete_remembers_the_link_so_search_skips_it(api, db):
    o = _new(api, source_url="https://news.example/grant")
    assert api.delete(f"/api/opportunities/{o['id']}").status_code == 204
    assert api.get("/api/opportunities", params={"kind": "funding"}).json()["items"] == []
    assert "https://news.example/grant" in svc.load_seen(db)


# ---- preview from a link -----------------------------------------------------------------------------------


def test_preview_fills_the_form_from_the_page(api, monkeypatch):
    page = svc.Page(
        url="https://tedco.example/builder",
        title="Builder Fund",
        text="The Builder Fund gives up to $100,000 to Maryland startups. Apply by " + future(20) + ".",
        image_url="https://tedco.example/img.jpg",
        links=[("Apply now", "https://tedco.example/apply")],
    )
    monkeypatch.setattr(svc, "read_page", lambda url, http=None: page)
    fake = use_ai(monkeypatch, lambda user: {
        "is_opportunity": True, "kind": "funding", "reason": "Open call.", "title": "Builder Fund",
        "organizer": "TEDCO", "amount": "Up to $100,000", "deadline": future(20), "region": "MD",
        "apply_url": "https://tedco.example/apply",
    })
    r = api.post("/api/opportunities/preview", json={"url": "https://tedco.example/builder", "kind": "funding"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["title"] == "Builder Fund" and p["organizer"] == "TEDCO" and p["amount"] == "Up to $100,000"
    assert p["deadline"] == future(20) and p["region"] == "MD"
    assert p["image_url"] == "https://tedco.example/img.jpg"
    assert "check you may use it" in p["image_credit"]
    assert p["apply_links"] == [{"text": "Apply now", "url": "https://tedco.example/apply"}]
    assert p["already_saved_id"] is None
    assert "Apply now -> https://tedco.example/apply" in fake.calls[0]  # the AI sees the page's apply links
    assert f"TODAY: {TODAY.isoformat()}" in fake.calls[0]


def test_preview_explains_an_unreadable_page(api, monkeypatch):
    def blocked(url, http=None):
        raise svc.PageUnreadable("This site doesn't let NewsAI read it automatically.")

    monkeypatch.setattr(svc, "read_page", blocked)
    r = api.post("/api/opportunities/preview", json={"url": "https://umbc.example/x"})
    assert r.status_code == 422
    assert "doesn't let NewsAI read it" in r.json()["detail"]


def test_preview_refuses_a_non_link(api):
    assert api.post("/api/opportunities/preview", json={"url": "not a link"}).status_code == 422


# ---- search ------------------------------------------------------------------------------------------------


@pytest.fixture
def collected(db):
    src = Source(name="Local news", url="https://local.example/feed", type="rss")
    db.add(src)
    db.flush()
    now = datetime.now(timezone.utc)
    rows = [
        ("https://local.example/pitch-night", "Baltimore pitch competition opens applications", "Win $10,000."),
        ("https://local.example/old-pitch", "Last year's pitch competition winners", "Recap."),
        ("https://local.example/weather", "Snow expected Friday", "Weather."),
        ("https://local.example/closed-pitch", "Startup competition: deadline passed", "Closed."),
    ]
    for url, title, summary in rows:
        db.add(RawArticle(source_id=src.id, url=url, title=title, feed_summary=summary, text=f"{title}. {summary} " * 30, fetched_at=now))
    db.commit()


def _ai_for_search(user: str) -> dict:
    if "pitch-night" in user:
        return {"is_opportunity": True, "kind": "pitch", "title": "Baltimore Pitch Night", "amount": "$10,000",
                "deadline": future(14), "region": "MD", "apply_url": "https://local.example/apply"}
    if "closed-pitch" in user:
        return {"is_opportunity": True, "kind": "pitch", "title": "Closed contest", "deadline": past()}
    if "news.example/accelerator" in user:
        return {"is_opportunity": True, "kind": "pitch", "title": "Accelerator demo day", "event_date": future(40)}
    return {"is_opportunity": False, "kind": None, "title": "-", "reason": "Reports past winners."}


def test_search_saves_open_ones_for_review_and_remembers_the_rest(api, db, collected, monkeypatch):
    news = [svc.Candidate(url="https://news.example/accelerator", title="Accelerator demo day announced", summary="DC startups.")]
    monkeypatch.setattr(svc, "search_candidates", lambda kind, http: (news, []))
    monkeypatch.setattr(svc, "read_page", lambda url, http=None: (_ for _ in ()).throw(svc.PageUnreadable("blocked")))
    fake = use_ai(monkeypatch, _ai_for_search)

    r = api.post("/api/opportunities/discover", json={"kind": "pitch"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(o["title"] for o in body["added"]) == ["Accelerator demo day", "Baltimore Pitch Night"]
    assert all(o["status"] == "review" and o["found_via"] == "search" for o in body["added"])
    assert body["closed"] == 1 and body["not_opportunities"] == 1  # the recap; the weather story is never sent
    assert body["checked"] == 4
    assert not any("weather" in c for c in fake.calls)

    # A second search reads nothing again: saved links and ruled-out links are both remembered.
    fake.calls.clear()
    again = api.post("/api/opportunities/discover", json={"kind": "pitch"}).json()
    assert again["added"] == [] and again["already_known"] == 4 and fake.calls == []

    saved = db.query(Opportunity).filter_by(title="Baltimore Pitch Night").one()
    assert saved.apply_url == "https://local.example/apply" and saved.region == "MD"


def test_search_reports_when_the_ai_is_down(api, collected, monkeypatch):
    monkeypatch.setattr(svc, "search_candidates", lambda kind, http: ([], []))

    class Down:
        name = "gemini"

        def available(self):
            return True

        def complete(self, *a, **k):
            raise RuntimeError("boom")

    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": Down()}, {}))
    r = api.post("/api/opportunities/discover", json={"kind": "pitch"})
    assert r.status_code == 503
    assert "AI is busy" in r.json()["detail"]
