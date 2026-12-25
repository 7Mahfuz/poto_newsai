"""Maryland MedTech: reading the Who's Who, telling accounts from share buttons, and the update's four steps."""

import base64

import pytest
from sqlalchemy import select

from app.models import MedtechLink, MedtechOrg, MedtechPerson, Upload
from app.services import medtech as m
from app.services.websearch import Hit

PHOTO = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8photo").decode()


def _card(name, li=True, org=("Acme Devices", "https://acme.com"), role="CEO", what=""):
    slug = name.split(",")[0].lower().replace(" ", "-")
    nm = f'<a class="nm" href="https://www.linkedin.com/in/{slug}/">{name}<span class="li" title="LinkedIn"></span></a>' if li else f'<span class="nm">{name}</span>'
    o = f'<a class="org" href="{org[1]}">{org[0]}</a>' if org else ""
    return f'<article class="card"><div class="ph"><img src="{PHOTO}"></div><h3>{nm}</h3><p class="role">{role}</p><p class="what">{what}</p>{o}</article>'


def _page(*cards):
    cards = [*cards, *[_card(f"Extra Person{c}", org=None) for c in "abcdefghij"]]
    return f'<section id="founders" class="sec"><h2>Founders &amp; CEOs</h2><p class="secnote">Note.</p>{"".join(cards)}</section>'


@pytest.mark.parametrize("url, want", [
    ("https://twitter.com/JuneBrainInc?ref_src=twsrc", ("x", "https://x.com/JuneBrainInc")),
    ("https://twitter.com/share?url=https://a.com", None),
    ("https://x.com/en/privacy", None),
    ("https://twitter.com/acme/status/123", None),
    ("https://www.linkedin.com/company/amplify-medtech/posts/?feedView=all", ("linkedin", "https://www.linkedin.com/company/amplify-medtech")),
    ("https://www.linkedin.com/shareArticle?mini=true", None),
    ("http://facebook.com/getrendia", ("facebook", "https://www.facebook.com/getrendia")),
    ("https://www.facebook.com/people/JuneBrain-Inc/100075825236539/", ("facebook", "https://www.facebook.com/people/JuneBrain-Inc/100075825236539")),
    ("https://www.facebook.com/sharer/sharer.php?u=x", None),
    ("https://www.instagram.com/p/abc/", None),
    ("https://www.youtube.com/watch?v=abc", None),
    ("https://www.youtube.com/nasaclip", ("youtube", "https://www.youtube.com/nasaclip")),
    ("//youtube.com", None),
    ("https://vimeo.com/1093137870?title=0", None),
    ("https://notfacebook.com/acme", None),
    ("javascript:void(0)", None),
])
def test_social_link(url, want):
    assert m.social_link(url) == want


def test_parse_directory():
    found = m.parse_directory(_page(_card("Melinda Hamer, MD, MPH", what="Sold &amp; built"), _card("Stan Smith", li=False)))
    first, second = found["people"][:2]
    assert found["sections"] == [{"key": "founders", "title": "Founders & CEOs", "note": "Note."}]
    assert (first["name"], first["credentials"], first["known_for"], first["org"]) == ("Melinda Hamer", "MD, MPH", "Sold & built", "Acme Devices")
    assert first["linkedin"] == "https://www.linkedin.com/in/melinda-hamer"
    assert second["linkedin"] is None


def test_a_redesigned_page_changes_nothing():
    with pytest.raises(m.MedtechError):
        m.parse_directory("<html><h1>New site</h1></html>")


@pytest.mark.parametrize("name, seen, ok", [
    ("Harpoon Medical", ("Edwards Lifesciences", "www.edwards.com"), False),
    ("Audacious Inquiry", ("AINQ | Federal Advisory", "ainq.com"), True),
    ("TCP Venture Capital", ("Home", "tcp.vc"), True),
    ("Tissue Analytics", ("Net Health", "www.nethealth.com"), False),
    ("Association of University Research Parks", ("Home | AURP", "aurp.org"), True),
])
def test_names_match(name, seen, ok):
    assert m.names_match(name, *seen) is ok


SITE = """<title>Acme Devices</title><meta name="description" content="Makes devices.">
<link type="application/rss+xml" href="/comments/feed/"><link type="application/rss+xml" href="/feed/">
<a href="https://twitter.com/acme">x</a><a href="https://twitter.com/intent/tweet">share</a>
<a href="https://www.linkedin.com/in/some-employee/">Staff</a><a href="/news">News</a><a href="/">Home</a>"""


def test_parse_site():
    got = m.parse_site(SITE, "https://acme.com", "Acme Devices")
    assert got["links"] == [("x", "https://x.com/acme"), ("news", "https://acme.com/news"), ("feed", "https://acme.com/feed/")]
    assert (got["description"], got["site_is_other"]) == ("Makes devices.", False)


def _person(name="Bill Niland", current=("Niland Consulting, LLC",)):
    return MedtechPerson(name=name, key="k", section="exits", profile={"name": name, "current": [{"company": c} for c in current]})


def test_search_results_need_more_than_the_name():
    org = MedtechOrg(name="Harpoon Medical", website="https://harpoon.com", site_is_other=False)
    judge = lambda url, title, text="": m.judge_hit(_person(), org, Hit(url=url, title=title, snippet=text))  # noqa: E731
    # Their own surname in a company name is no evidence.
    assert judge("https://www.instagram.com/bniland1", "Bill Niland (@bniland1)", "97 followers") is None
    assert judge("https://www.facebook.com/bill.n", "Bill Niland - Facebook", "Executive chef. Lives in Ocean City, Maryland") is None
    umb = MedtechOrg(name="University of Maryland, Baltimore", website="https://umaryland.edu", site_is_other=False)
    chef = Hit(url="https://www.facebook.com/bill.n", title="Bill Niland - Facebook", snippet="University of Maryland. From Baltimore. Chef.")
    assert m.judge_hit(_person(), umb, chef) is None
    assert judge("https://x.com/someone", "Someone Else", "Harpoon Medical") is None
    assert judge("https://x.com/bniland", "Bill Niland / X", "Sold Harpoon") == ("x", "https://x.com/bniland", "check")
    assert judge("https://harpoon.com/team/bill-niland", "Bill Niland") == ("bio", "https://harpoon.com/team/bill-niland", "ok")
    assert judge("https://harpoon.com/news/bill-niland-wins", "Bill Niland wins") is None
    assert judge("https://harpoon.com/bill-niland-chosen-for-leadership-program-2025", "Bill Niland chosen") is None


PROFILE = {"firstName": "Ann", "lastName": "Lee", "headline": "CEO", "emails": ["ann@x.com"], "location": {"linkedinText": "Baltimore, Maryland"},
           "currentPosition": [{"position": "CEO", "companyName": "Beta Labs"}], "receivedRecommendations": [{"givenBy": "Someone"}],
           "experience": [{"position": "CEO", "companyName": "Beta Labs", "companyLinkedinUrl": "https://www.linkedin.com/company/beta-labs/"}]}


@pytest.fixture
def web(monkeypatch):
    """A fake web: the directory, one readable and one blocked website, LinkedIn and the search. Counts the calls."""
    calls = {"profiles": [], "blocked": [], "search": 0}
    pages = {m.DIRECTORY_URL: _page(_card("Ann Lee, PhD", org=("Beta Labs", "https://beta.com")), _card("Bob Ray"))}

    def get(url):
        if url == "https://beta.com":
            raise m.MedtechError("The site answered HTTP 403.")
        return pages.get(url, SITE), url

    def profiles(urls):
        calls["profiles"].append(len(urls))
        return {u: PROFILE for u in urls if "ann-lee" in u or "bob" in u or "extra" in u}

    def search(q):
        calls["search"] += 1
        return [Hit(url="https://x.com/annlee", title="Ann Lee / X", snippet="Beta Labs, Baltimore")] if "Ann" in q else []

    monkeypatch.setattr(m, "_get_page", get)
    monkeypatch.setattr(m, "_read_blocked", lambda urls: calls["blocked"].extend(urls) or {u: "<title>Beta Labs</title>" for u in urls})
    monkeypatch.setattr(m, "_read_profiles", profiles)
    monkeypatch.setattr(m, "_search", search)
    from app.services import social_posts

    monkeypatch.setattr(social_posts, "configured", lambda: True)
    return {"calls": calls, "pages": pages}


def test_collect_follows_the_links_and_pays_once(db, web):
    m.collect(db)
    ann = db.scalar(select(MedtechPerson).where(MedtechPerson.key == "ann-lee"))
    assert (ann.credentials, ann.location, ann.profile["current"][0]["company"]) == ("PhD", "Baltimore, Maryland", "Beta Labs")
    assert "ann@x.com" not in str(ann.profile) and "Someone" not in str(ann.profile)
    assert db.get(Upload, ann.photo_id).data == b"\xff\xd8photo"
    beta = db.get(MedtechOrg, ann.org_id)
    assert web["calls"]["blocked"] == ["https://beta.com"] and beta.site_read_at
    # Its website links no LinkedIn page: Ann's work history has it.
    li = db.scalar(select(MedtechLink).where(MedtechLink.org_id == beta.id, MedtechLink.platform == "linkedin"))
    assert (li.url, li.status, li.found_on) == ("https://www.linkedin.com/company/beta-labs", "ok", "linkedin")
    x = db.scalar(select(MedtechLink).where(MedtechLink.person_id == ann.id, MedtechLink.platform == "x"))
    assert x.status == "check"
    assert web["calls"]["profiles"] == [10, 2]  # a free Apify plan's limit per run

    # An editor removes the account; the next update neither brings it back nor pays again. Bob left the directory.
    m.set_link(db, x.id, "removed")
    searches = web["calls"]["search"]
    web["pages"][m.DIRECTORY_URL] = _page(_card("Ann Lee, PhD", org=("Beta Labs", "https://beta.com")))
    m.collect(db)
    assert web["calls"]["profiles"] == [10, 2] and web["calls"]["search"] == searches
    assert x.status == "removed"
    assert db.scalar(select(MedtechPerson).where(MedtechPerson.key == "bob-ray")).listed is False


def test_one_failing_step_does_not_stop_the_others(db, web, monkeypatch):
    monkeypatch.setattr(m, "_read_profiles", lambda urls: {})
    m.collect(db)
    st = m.status(db)
    assert not st["running"] and "Apify stopped answering" in st["errors"][0]
    assert st["waiting"]["profiles"] == 12 and st["waiting"]["sites"] == 0


def test_api(api, sqlite_session_factory, web):
    with sqlite_session_factory() as s:
        m.collect(s)
    got = api.get("/api/medtech").json()
    ann = got["people"][0]
    assert ann["name"] == "Ann Lee" and "about" not in ann
    assert api.get(ann["photo"]).content == b"\xff\xd8photo"
    assert api.get(f"/api/medtech/people/{ann['id']}").json()["profile"]["experience"]
    assert api.get("/api/medtech/people/999").status_code == 404

    added = api.post("/api/medtech/links", json={"url": "instagram.com/annlee", "person_id": ann["id"]})
    assert added.status_code == 201 and added.json()["platform"] == "instagram"
    assert api.post("/api/medtech/links", json={"url": "https://www.instagram.com/annlee/", "person_id": ann["id"]}).status_code == 422
    assert api.post("/api/medtech/links", json={"url": "https://a.com"}).status_code == 422
    assert api.patch(f"/api/medtech/links/{added.json()['id']}", json={"status": "removed"}).status_code == 200
    assert "instagram" not in str(api.get("/api/medtech").json()["people"][0]["links"])


def test_copy_into_another_database(db, web):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db import Base
    from scripts.medtech_copy import copy

    m.collect(db)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as dst:
        dst.add(MedtechLink(platform="x", url="https://x.com/other", found_on="editor"))  # ids differ from the source's
        dst.flush()
        assert copy(db, dst)["people"] == 12
        dst.commit()
        ann = dst.scalar(select(MedtechPerson).where(MedtechPerson.key == "ann-lee"))
        assert dst.get(MedtechOrg, ann.org_id).name == "Beta Labs" and dst.get(Upload, ann.photo_id)
        with pytest.raises(SystemExit):
            copy(db, dst)
    engine.dispose()


def test_editor_adds_a_person_and_only_they_are_read(api, sqlite_session_factory, web):
    with sqlite_session_factory() as s:
        m.collect(s)
        before = len(web["calls"]["profiles"])
        body = {"name": "Eve Extra, MD", "role": "CEO", "new_section": "Investors we follow", "new_org": "Gamma Bio", "new_org_website": "gamma.com",
                "linkedin": "linkedin.com/in/eve-extra?trk=x"}
        eve = api.post("/api/medtech/people", json=body)
        assert eve.status_code == 201, eve.text
        eve = eve.json()
        assert (eve["name"], eve["credentials"], eve["added_by"], eve["links"][0]["url"]) == (
            "Eve Extra", "MD", "editor", "https://www.linkedin.com/in/eve-extra")
        m.collect(s, m.Only(person_id=eve["id"], org_id=eve["org_id"]))
        assert web["calls"]["profiles"][before:] == [1]
        s.expire_all()
        assert s.get(MedtechPerson, eve["id"]).headline == "CEO" and s.get(MedtechOrg, eve["org_id"]).site_read_at

        for bad in ({"name": "eve extra", "section": "founders"}, {"name": "New One", "section": "nope"},
                    {"name": "New One", "section": "founders", "linkedin": "https://www.linkedin.com/company/acme"},
                    {"name": "New One", "section": "founders", "linkedin": body["linkedin"]},
                    {"name": "New One", "section": "founders", "new_org": "X", "new_org_website": "not a site"}):
            assert api.post("/api/medtech/people", json=bad).status_code == 422
        assert all(p["name"] != "New One" for p in api.get("/api/medtech").json()["people"])

        # The next update keeps someone who isn't in the directory, and the editor's own section.
        m.collect(s)
        got = api.get("/api/medtech").json()
        assert next(p for p in got["people"] if p["name"] == "Eve Extra")["listed"]
        assert "Investors we follow" in [x["title"] for x in got["sections"]]


def test_an_update_never_undoes_an_editor(api, sqlite_session_factory, web):
    with sqlite_session_factory() as s:
        m.collect(s)
        people = {p["name"]: p for p in api.get("/api/medtech").json()["people"]}
        ann, bob = people["Ann Lee"], people["Bob Ray"]
        assert api.patch(f"/api/medtech/people/{ann['id']}", json={"name": "Ann Lee", "role": "Chair"}).status_code == 200
        # An organization with people can't be removed; without them it can.
        assert "Bob Ray" in api.delete(f"/api/medtech/orgs/{bob['org_id']}").json()["detail"]
        assert api.delete(f"/api/medtech/people/{bob['id']}").status_code == 204
        assert api.delete(f"/api/medtech/orgs/{bob['org_id']}").status_code == 204
        m.collect(s)
        got = api.get("/api/medtech").json()
        names = {p["name"]: p for p in got["people"]}
        assert names["Ann Lee"]["role"] == "Chair" and names["Ann Lee"]["org_id"] == ann["org_id"]
        assert "Bob Ray" not in names and "Acme Devices" not in [o["name"] for o in got["orgs"]]
        # Adding him again brings him back, with the profile already read.
        back = api.post("/api/medtech/people", json={"name": "Bob Ray", "section": "founders"}).json()
        assert back["id"] == bob["id"] and back["headline"] == "CEO"


def test_add_and_edit_an_organization(api, web):
    org = api.post("/api/medtech/orgs", json={"name": "Delta Health", "website": "delta.com"}).json()
    assert api.post("/api/medtech/orgs", json={"name": "Delta Health", "website": "https://www.delta.com/"}).status_code == 422
    assert api.post("/api/medtech/orgs", json={"name": "Delta", "website": "https://x.com/delta"}).status_code == 422
    assert api.patch(f"/api/medtech/orgs/{org['id']}", json={"name": "Delta", "description": "Ours"}).status_code == 200
    got = api.get("/api/medtech").json()["orgs"][0]
    assert (got["name"], got["website"], got["description"], got["added_by"]) == ("Delta", "https://delta.com", "Ours", "editor")


def test_an_added_news_page_is_read_for_news(api, sqlite_session_factory):
    from app.services import medtech_news

    org = api.post("/api/medtech/orgs", json={"name": "Zed Medical"}).json()["id"]
    add = lambda url, **kw: api.post("/api/medtech/links", json={"url": url, "org_id": org, **kw}).json()["platform"]  # noqa: E731
    assert add("https://zed.com") == "website"
    assert add("https://zed.com/news", kind="news") == "news"
    assert add("https://zed.com/feed", kind="feed") == "feed"
    assert add("https://www.linkedin.com/company/zed", kind="news") == "linkedin"  # a social page stays one
    with sqlite_session_factory() as db:
        zed = next(o for o in medtech_news.organizations(db) if o["name"] == "Zed Medical")
    assert [f["url"] for f in zed["feeds"]] == ["https://zed.com/news", "https://zed.com/feed"]


def test_an_editor_corrects_a_link(api):
    org = api.post("/api/medtech/orgs", json={"name": "Zed Medical"}).json()["id"]
    add = lambda url: api.post("/api/medtech/links", json={"url": url, "org_id": org}).json()["id"]  # noqa: E731
    links = lambda: sorted((x["platform"], x["url"]) for x in api.get("/api/medtech").json()["orgs"][0]["links"])  # noqa: E731
    x, page = add("https://x.com/wrong"), add("https://zed.com/news")
    assert api.put(f"/api/medtech/links/{x}", json={"url": "https://x.com/zed"}).status_code == 200
    assert api.put(f"/api/medtech/links/{page}", json={"url": "https://zed.com/news", "kind": "news"}).status_code == 200  # only its kind
    assert links() == [("news", "https://zed.com/news"), ("x", "https://x.com/zed")]
    # Refused: nothing changes
    assert api.put(f"/api/medtech/links/{page}", json={"url": "https://x.com/zed"}).status_code == 422
    assert api.put(f"/api/medtech/links/{page}", json={"url": "nonsense"}).status_code == 422
    assert api.put(f"/api/medtech/links/{x}", json={"url": "https://x.com/again"}).status_code == 422  # already replaced
    assert links() == [("news", "https://zed.com/news"), ("x", "https://x.com/zed")]
