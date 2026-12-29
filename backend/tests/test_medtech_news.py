"""News from the Maryland MedTech list: which pages are read, the news check, posts, the hourly steps, the dashboard."""

from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.models import AppSetting, DeskItem, GeneratedArticle, MedtechLink, MedtechOrg, MedtechPerson
from app.services import daily_desk, medtech_news, pipeline, potomac24_scan, social_posts
from app.services import potomac24_list as p24
from app.services.llm import router as llm

NOW = datetime.now(timezone.utc)


def test_being_written_lists_and_clears_each_news_list_apart(api, db):
    from app.models import DraftJob

    ids = {}
    for stream in ("p24", "medtech", "general"):
        item = DeskItem(url=f"https://{stream}.example/a", title=stream, title_key=stream, org_name="Org", section="news", stream=stream, status="drafted")
        db.add(item)
        db.flush()
        job = DraftJob(title=stream, status="done", request={"desk_item_id": item.id, "items": []})
        db.add(job)
        db.flush()
        ids[stream] = job.id
    picked = DraftJob(title="picked", status="done", request={"items": []})
    db.add(picked)
    db.commit()

    def listed_jobs():
        return {j["id"]: j["stream"] for j in api.get("/api/draft-jobs").json()}

    assert listed_jobs() == {**{v: k for k, v in ids.items()}, picked.id: "p24"}
    assert api.post("/api/draft-jobs/clear-finished?stream=medtech").status_code == 204
    assert listed_jobs() == {ids["p24"]: "p24", ids["general"]: "general", picked.id: "p24"}
    assert api.post("/api/draft-jobs/clear-finished").status_code == 204
    assert listed_jobs() == {}


def org(db, name, website=None, **k):
    o = MedtechOrg(key=name.lower(), name=name, website=website, **k)
    db.add(o)
    db.flush()
    return o


def link(db, owner, platform, url, status="ok", found_on="website"):
    who = {"person_id": owner.id} if isinstance(owner, MedtechPerson) else {"org_id": owner.id}
    db.add(MedtechLink(platform=platform, url=url, status=status, found_on=found_on, **who))


@pytest.fixture()
def listed(db, monkeypatch):
    monkeypatch.setattr(p24, "load", lambda _db: {"organizations": [
        {"id": "tedco", "name": "TEDCO", "group": "core", "links": {"website": "https://www.tedcomd.com/", "linkedin": "https://www.linkedin.com/company/tedco/"}}]})
    acme = org(db, "Acme Medical", "https://acme.example/", logo_url="https://acme.example/logo.png")
    link(db, acme, "feed", "https://acme.example/feed")
    link(db, acme, "news", "https://acme.example/news")
    link(db, acme, "linkedin", "https://www.linkedin.com/company/acme-medical/")
    link(db, acme, "facebook", "https://www.facebook.com/acme", status="check")  # not confirmed yet
    link(db, acme, "x", "https://x.com/acme")
    tedco = org(db, "TEDCO", "https://www.tedcomd.com/")
    link(db, tedco, "linkedin", "https://www.linkedin.com/company/tedco")
    sold = org(db, "Harpoon", "https://bigparent.example/", site_is_other=True)
    link(db, sold, "news", "https://bigparent.example/news")
    link(db, sold, "facebook", "https://www.facebook.com/harpoon", found_on="editor")
    gone = org(db, "Hidden Co", "https://hidden.example/", hidden=True)
    link(db, gone, "news", "https://hidden.example/news")
    jo = MedtechPerson(key="jo doe", name="Jo Doe", section="founders", org_id=acme.id, photo_id="abc")
    db.add(jo)
    db.flush()
    link(db, jo, "linkedin", "https://www.linkedin.com/in/jo-doe-123/", found_on="directory")
    db.add(AppSetting(key="medtech_sections", value=[{"key": "founders", "title": "Founders", "note": None}, {"key": "capital", "title": "Capital", "note": None}]))
    db.commit()
    return {"acme": f"medtech-org-{acme.id}", "sold": f"medtech-org-{sold.id}", "jo": f"medtech-person-{jo.id}"}


def answers(monkeypatch, fn):
    calls = []

    class Fake:
        providers: dict = {}

        def complete_json(self, task, system, user):
            calls.append((task, user))
            return fn(user), "fake"

    monkeypatch.setattr(llm, "get_router", lambda: Fake())
    return calls


def item(db, title, **k):
    k = {"url": f"https://acme.example/{title.replace(' ', '-')}", "status": "queued", "stream": "medtech", "published_at": NOW, "channel": "news", "org_id": "o", "org_name": "Acme", "section": "news", **k}
    d = DeskItem(title=title, title_key=title.lower(), found_at=NOW, attempts=0, **k)
    db.add(d)
    db.commit()
    return d


def test_which_links_are_read(db, listed):
    by = {o["id"]: o for o in medtech_news.organizations(db)}
    assert set(by) == set(listed.values())  # not TEDCO (on the Potomac24 list), not the removed one
    acme = by[listed["acme"]]
    assert [(f["type"], f["url"]) for f in acme["feeds"]] == [("rss", "https://acme.example/feed"), ("website", "https://acme.example/news")]
    assert "facebook" not in acme["links"] and acme["sections"] == ["founders"]
    sold = by[listed["sold"]]  # the buyer's website isn't Harpoon's news, but a page an editor added is read
    assert not sold["feeds"] and "website" not in sold["links"] and sold["links"]["facebook"]
    assert by[listed["jo"]]["logo"] == "/api/uploads/abc"
    pages = medtech_news.pages(db)
    assert [p["org_name"] for p in pages["linkedin"]] == ["Acme Medical", "Jo Doe"] and len(pages["facebook"]) == 1
    assert [p["org_id"] for p in social_posts.pages(db, {listed["jo"]}, "medtech")["linkedin"]] == [listed["jo"]]
    assert {o["id"] for o in daily_desk.org_choices(db, "medtech")} == set(listed.values())
    assert daily_desk.org_entry(db, listed["acme"])["links"]["website"] == "https://acme.example/"


def test_only_news_is_written(db, listed, monkeypatch):
    good, party = item(db, "Acme raises 5 million"), item(db, "Happy holidays from our team")
    calls = answers(monkeypatch, lambda user: {"items": [{"n": 1, "news": True, "why": "funding"}, {"n": 2, "news": False, "why": "a greeting"}, {"n": 9, "news": False}, "x"]})
    assert medtech_news.keep_news(db, [good, party]) == [good]
    db.refresh(party)
    assert party.status == "skipped" and "a greeting" in party.error and good.status == "queued"
    assert medtech_news.keep_news(db, [good, party]) == [good] and len(calls) == 1 and calls[0][0] == "news_check"


def test_without_ai_nothing_is_held_back(db, monkeypatch):
    d = item(db, "Acme opens a lab")

    class Down:
        def complete_json(self, *a):
            raise llm.LLMError("busy")

    monkeypatch.setattr(llm, "get_router", lambda: Down())
    assert medtech_news.keep_news(db, [d]) == [d] and d.status == "queued"


def test_a_labs_list_of_papers_is_not_news(db, monkeypatch):
    calls = answers(monkeypatch, lambda user: {"items": []})
    d = item(db, "Oral fungal infection affects innate immunity", summary="Publication ID 10972 Digital Object Identifier 10.1158/0008-5472 FNL Authors Sun Z")
    assert medtech_news.keep_news(db, [d]) == [] and d.status == "skipped" and "journal paper" in d.error and not calls


def _scan(monkeypatch, items):
    seen = []

    def fake(orgs):
        seen.append(orgs)
        return {"items": [dict(i) for i in items(orgs)], "feeds": [{"ok": True, "org_name": "Acme Medical"}], "scanned_at": NOW}

    monkeypatch.setattr(potomac24_scan, "scan", fake)
    return seen


def found(o, title, published_at=None):
    return {"org_id": o["id"], "org_name": o["name"], "feed_id": o["feeds"][0]["id"], "feed_label": "News page", "channel": "news", "category": "Health",
            "title": title, "url": f"https://acme.example/news/{title.replace(' ', '-').lower()}", "summary": "", "published_at": published_at, "event_start": None}


def test_scan_reads_dates_and_stores_its_own_news(db, listed, monkeypatch):
    daily_desk.set_auto_news(db, True)
    opened = []
    monkeypatch.setattr(medtech_news, "_read_date", lambda url: opened.append(url) or NOW - timedelta(days=2))
    seen = _scan(monkeypatch, lambda orgs: [found(orgs[0], "Acme wins FDA clearance for its heart valve"), found(orgs[0], "Old trial story from Acme", NOW - timedelta(days=40))])
    out = medtech_news.step_scan(db, [])
    assert [o["id"] for o in seen[0]] == [listed["acme"]]  # only those with a website feed or news page
    assert out["found"] == 2 and out["queued"] == 1 and len(opened) == 1
    rows = {d.title: d for d in db.query(DeskItem)}
    assert {d.stream for d in rows.values()} == {"medtech"} and rows["Old trial story from Acme"].status == "older"
    medtech_news.step_scan(db, [])
    assert len(opened) == 1  # a link already on the desk isn't opened again


def test_posts_of_the_people_and_organizations(db, listed, monkeypatch):
    """The actor answers for a person under another name than the listed page: the page it was asked for decides."""
    author = {"publicIdentifier": "someone-else", "name": "J. Doe"}
    raw = {"query": {"targetUrl": "https://www.linkedin.com/in/jo-doe-123/", "postedLimit": "week"}, "author": author}
    match = social_posts._li_org(raw, author, medtech_news.pages(db)["linkedin"])
    assert match["org_id"] == listed["jo"]


def test_two_lists_never_read_posts_at_once(db, listed, monkeypatch):
    monkeypatch.setattr(get_settings(), "apify_token", "t")
    state = social_posts.begin(db, ["linkedin"], stream="medtech")
    assert state["stream"] == "medtech" and social_posts.state(db) is None
    with pytest.raises(social_posts.SocialBusy, match="Maryland MedTech"):
        social_posts.begin(db, ["linkedin"])


def test_hourly_steps_follow_the_switch(db, monkeypatch, sqlite_session_factory):
    ran = []
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(daily_desk, "step_scan", lambda *a, **k: ran.append("scan") or {})
    monkeypatch.setattr(daily_desk, "step_write", lambda *a, **k: ran.append("write") or {})
    monkeypatch.setattr(pipeline.opportunity_story, "step_cards", lambda *a, **k: {})
    monkeypatch.setattr(medtech_news, "step_scan", lambda *a, **k: ran.append("medtech_scan") or {})
    monkeypatch.setattr(medtech_news, "step_write", lambda *a, **k: ran.append("medtech_write") or {})
    from app.models import PipelineRun

    def go():
        run = PipelineRun(trigger="manual", status="running")
        db.add(run)
        db.commit()
        ran.clear()
        assert pipeline.execute(run.id).status == "success"
        return list(ran)

    assert go() == ["scan", "write"]  # automatic news off
    daily_desk.set_auto_news(db, True)
    assert go() == ["scan", "write", "medtech_scan", "medtech_write"]
    assert go() == ["scan", "write", "medtech_write"]  # its pages were read less than 6 hours ago


def test_dashboard_shows_only_the_two_news_lists(db, api, listed):
    a = GeneratedArticle(headline="Acme raises money", slug="a", category="Health", body_md="x", status="draft", stream="medtech")
    b = GeneratedArticle(headline="TEDCO funds five", slug="b", category="Business", body_md="x", status="draft", stream="p24")
    db.add_all([a, b, GeneratedArticle(headline="General", slug="c", category="Business", body_md="x", status="draft", stream="general")])
    db.flush()
    item(db, "Acme raises money", status="drafted", article_id=a.id, org_id=listed["acme"], org_name="Acme Medical")
    d = api.get("/api/dashboard").json()
    assert d["p24"]["draft"] == 1 and [x["headline"] for x in d["p24"]["latest"]] == ["TEDCO funds five"]
    m = d["medtech"]
    assert (m["people"], m["orgs"], m["to_check"], m["draft"]) == (1, 3, 1, 1) and m["latest"][0]["org_name"] == "Acme Medical"
    assert m["sections"][0] == {"key": "founders", "title": "Founders", "note": None, "people": 1, "orgs": 1, "drafts": 1, "draft_org_ids": [listed["acme"]]}
    assert m["sections"][1]["people"] == 0 and "sources" not in d
    desk = api.get("/api/desk?stream=medtech").json()
    assert desk["stream"] == "medtech" and desk["auto"]["orgs"] == 3
    assert api.get("/api/desk/orgs/drafts?stream=medtech").json()["orgs"][0] | {"latest_at": None} == {
        "id": listed["acme"], "name": "Acme Medical", "region": None, "logo": "https://acme.example/logo.png", "drafts": 1, "latest_at": None}


def test_news_so_far_per_leader_and_organization(db, api, listed):
    def story(headline, org_id, status="draft", stream="medtech", again=False):
        a = GeneratedArticle(headline=headline, slug=headline, category="Health", body_md="x", status=status, stream=stream)
        db.add(a)
        db.flush()
        for n in range(1 + again):
            item(db, f"{headline} {n}", status="drafted", article_id=a.id, org_id=org_id, stream=stream)
        return a.id

    new = story("New", listed["acme"], again=True)  # its page and its post: one story
    opened = story("Opened", listed["acme"])
    done = story("Approved", listed["acme"], status="approved")
    post = story("Post", listed["jo"])
    funds = story("TEDCO funds five", "tedco", stream="p24")  # read by the Potomac24 list
    story("Other", "someone-else", stream="p24")
    for i in (opened, done):
        api.post(f"/api/articles/{i}/views")
    news = api.get("/api/medtech/news").json()
    assert {a["id"]: (a["status"], a["checked"]) for a in news[listed["acme"]]} == {
        new: ("draft", False), opened: ("draft", True), done: ("approved", False)}
    assert len(news[listed["acme"]]) == 3
    assert [a["id"] for a in news[listed["jo"]]] == [post]
    tedco = next(o for o in api.get("/api/medtech").json()["orgs"] if o["name"] == "TEDCO")["id"]
    assert [(a["id"], a["stream"]) for a in news[f"medtech-org-{tedco}"]] == [(funds, "p24")]
    assert set(news) == {listed["acme"], listed["jo"], f"medtech-org-{tedco}"}


def test_refresh_reads_websites_and_posts(db, api, listed, monkeypatch):
    monkeypatch.setattr(get_settings(), "apify_token", "t")
    began = []
    import app.api.desk as desk_api

    monkeypatch.setattr(desk_api.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: began.append(args)})())
    day = daily_desk.eastern_day(NOW).isoformat() if hasattr(daily_desk, "eastern_day") else NOW.date().isoformat()
    r = api.post("/api/desk/refresh", json={"date_from": day, "date_to": day, "stream": "medtech", "org_ids": [listed["acme"]], "social": True})
    assert r.status_code == 202, r.text
    assert r.json()["org_names"] == ["Acme Medical"] and began and social_posts.state(db, "medtech")["status"] == "running"
