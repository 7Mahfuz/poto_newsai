"""Apply / register / donate / volunteer / take-part links: found in pages and social posts, and highlighted in
the story's "How to get involved" box."""

import json
from types import SimpleNamespace

from app.services import links
from tests.test_opportunity_story import card, fake_llm, jobs_inline  # noqa: F401 - fixtures
from tests.test_story_type_links import _draft

ORG_PAGE = """<html><body>
<header><a href="/donate">Donate</a><a href="/login">Log in</a></header>
<nav><a href="/volunteer">Volunteer</a></nav>
<main><article><header><h1>Winter coat drive</h1></header>
<p>""" + "The foundation collects coats for families across the county this winter. " * 10 + """
Residents can <a href="https://givebutter.com/coat-drive">make a donation online</a>,
<a href="https://www.signupgenius.com/go/coats">sign up to volunteer at a sorting shift</a>, or
<a href="https://forms.gle/abc123">take our survey</a> on where to add drop-off sites.
Read <a href="https://news.example/2026/12/survey-finds-shortage">the survey that found a shortage</a>.</p>
<a class="btn" href="https://foundation.example/events/gala/register">Get tickets</a>
</article></main>
<aside><a href="https://outlet.example/donate">Support our journalism</a>
<a href="https://outlet.example/give">Give now</a></aside>
<footer><a href="/donate">Donate</a></footer></body></html>"""


def test_new_kinds_from_words_and_addresses():
    assert links.link_kind("https://x.example/a", "Donate today") == "donate"
    assert links.link_kind("https://x.example/a", "Sign up to volunteer") == "volunteer"
    assert links.link_kind("https://x.example/a", "Take the survey") == "participate"
    assert links.link_kind("https://x.example/a", "Submit public comments") == "participate"
    assert links.link_kind("https://www.gofundme.com/f/x", "") == "donate"
    assert links.link_kind("https://org.example/donate", "") == "donate"
    assert links.link_kind("https://www.change.org/p/save-it", "") == "participate"
    # A story's slug is not an action: "/survey-finds-..." or "/donated-..." are articles.
    assert links.link_kind("https://news.example/2026/12/survey-finds-shortage", "the report") == "link"
    assert links.link_kind("https://news.example/donated-land-becomes-park", "the park") == "link"
    # The old kinds are unchanged.
    assert links.link_kind("https://x.example/a", "Apply now") == "apply"
    assert links.link_kind("https://www.eventbrite.com/e/1", "") == "register"


def test_page_links_skip_site_chrome_and_the_outlets_own_appeals():
    found = links.page_links(ORG_PAGE, "https://foundation.example/news/coats")
    by_url = {x["url"]: x for x in found}
    assert by_url["https://givebutter.com/coat-drive"]["kind"] == "donate"
    assert by_url["https://www.signupgenius.com/go/coats"]["kind"] == "volunteer"
    assert by_url["https://forms.gle/abc123"]["kind"] == "participate"
    assert by_url["https://news.example/2026/12/survey-finds-shortage"]["kind"] == "link"
    gala = by_url["https://foundation.example/events/gala/register"]
    assert gala["kind"] == "register"
    # Menus, page header, footer, logins and the sidebar's appeals for the site itself are left out.
    for url in ("https://foundation.example/donate", "https://foundation.example/volunteer",
                "https://foundation.example/login", "https://outlet.example/donate", "https://outlet.example/give"):
        assert url not in by_url, url


def test_post_links_take_their_kind_from_the_words_around_them():
    text = ("Our coat drive is on!\n\nDonate here 👉 https://givebutter.com/coats\n\n"
            "Want to help sort? Volunteer: https://lnkd.in/abc\n\nPhotos from last year https://org.example/2025/photos")
    out = links.text_links(text, ["https://givebutter.com/coats", "https://org.example/2025/photos", "https://lnkd.in/abc"])
    assert [(x["url"], x["kind"]) for x in out] == [
        ("https://givebutter.com/coats", "donate"),
        ("https://org.example/2025/photos", "link"),
        ("https://lnkd.in/abc", "volunteer"),
    ]


def test_social_post_source_keeps_its_links(db):
    from app.services import social_posts

    note = {"platform": "linkedin", "url": "https://www.linkedin.com/posts/org_activity-1", "author": "Org",
            "text": "Applications are open for our spring cohort. Apply by Jan 5: https://org.example/apply",
            "links": ["https://org.example/apply"], "short_links": [], "published_at": None}
    raw = social_posts.post_source(db, note, "Org", "Applications are open")
    assert raw.links == [{"url": "https://org.example/apply", "text": "", "kind": "apply"}]


def test_box_lists_the_actions_and_replaces_an_old_one():
    srcs = [SimpleNamespace(text="Applications close Jan 5. Tickets for the gala are on sale.", links=[
        {"url": "https://forms.example/apply", "text": "Apply now", "kind": "apply"},
        {"url": "https://forms.example/apply#top", "text": "again", "kind": "apply"},  # the same address
        {"url": "https://gala.example/tickets", "text": "Annual gala tickets", "kind": "register", "in": "page"},
        {"url": "https://x.example/report", "text": "report", "kind": "link"},
    ]), SimpleNamespace(text="Nothing about giving here.", links=[
        # Found outside the article, and this source never speaks of donating: not for this story.
        {"url": "https://other.example/donate", "text": "Donate", "kind": "donate", "in": "page"},
        {"url": "https://g.example/coats", "text": "Give to the coat drive", "kind": "donate"},
    ])]
    found = links.story_action_links(srcs)
    assert [x["url"] for x in found] == ["https://forms.example/apply", "https://gala.example/tickets", "https://g.example/coats"]
    body = links.with_action_box("First paragraph.\n\nLast paragraph.", found)
    assert body == (
        "First paragraph.\n\nLast paragraph.\n\n"
        "> **How to get involved**\n"
        "> - **Apply:** [forms.example/apply](https://forms.example/apply)\n"  # "Apply now" says nothing more
        "> - **Register:** [Annual gala tickets](https://gala.example/tickets)\n"
        "> - **Donate:** [Give to the coat drive](https://g.example/coats)"
    )
    again = links.with_action_box(body, found[:1])
    assert again.count("How to get involved") == 1 and "gala" not in again
    assert links.with_action_box(body, []) == "First paragraph.\n\nLast paragraph."
    assert links.split_action_box(body)[1].startswith("> **How to get involved**")


def test_box_link_addresses_stay_valid_markdown():
    box = links.action_box([{"url": "https://x.example/a form (2027)", "text": "The [new] form for 2027 applicants", "kind": "apply"}])
    assert "(https://x.example/a%20form%20%282027%29)" in box
    assert "[The (new) form for 2027 applicants]" in box


def test_written_draft_ends_with_the_box(api, db, fake_llm, jobs_inline):  # noqa: F811
    from app.models import GeneratedArticle

    o = card(db, "Spring Pitch Night", kind="pitch", days=10)
    assert api.post("/api/opportunities/write-story", json={"ids": [o.id]}).status_code == 202
    gen = db.query(GeneratedArticle).one()
    assert gen.body_md.rstrip().endswith("(https://tedco.example/apply)")
    assert "> **How to get involved**" in gen.body_md and "> - **Apply:**" in gen.body_md


def test_add_box_to_an_older_draft(api, db):
    gen = _draft(db, links_=[{"url": "https://forms.example/apply", "text": "Spring cohort application", "kind": "apply"}])
    r = api.post(f"/api/articles/{gen.id}/action-box")
    assert r.status_code == 200, r.text
    assert r.json()["body_md"].endswith("> - **Apply:** [Spring cohort application](https://forms.example/apply)")
    assert api.post(f"/api/articles/{gen.id}/action-box").json()["body_md"].count("How to get involved") == 1

    none = _draft(db, "No links", url="https://org.example/none", links_=[{"url": "https://x.example/r", "text": "r", "kind": "link"}])
    r = api.post(f"/api/articles/{none.id}/action-box")
    assert r.status_code == 409 and "No apply, register, donate" in r.json()["detail"]


def test_older_social_post_draft_gets_links_from_the_post_text(api, db):
    gen = _draft(db, url="https://www.linkedin.com/posts/org_activity-2")
    src = gen.sources[0]
    src.text = "Org posted on LinkedIn:\n\nOur gala is March 3. Register now: https://gala.example/rsvp"
    src.links = None
    db.commit()
    r = api.post(f"/api/articles/{gen.id}/action-box")
    assert r.status_code == 200, r.text
    assert "> - **Register:** [gala.example/rsvp](https://gala.example/rsvp)" in r.json()["body_md"]


def test_polish_keeps_the_box_word_for_word(db, monkeypatch):
    from app.services import writer
    from app.services.llm.router import LLMRouter
    from tests.test_opportunity_story import FakeProvider

    box = "> **How to get involved**\n> - **Apply:** [Spring cohort](https://forms.example/apply)"
    seen = {}

    class Mangler(FakeProvider):
        def complete(self, system, user, **kw):
            seen["user"] = user
            return json.dumps({"body_md": "Shorter text.\n\n> **How to get involved**\n> - Apply here"})

    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": Mangler()}, {}))
    out = writer.polish_body(db, f"Long text.\n\n{box}", "shorter")
    assert "How to get involved" not in seen["user"]
    assert out["body_md"] == f"Shorter text.\n\n{box}"


def test_a_platforms_own_links_are_not_tickets():
    page = "https://www.eventbrite.com/e/founders-breakfast-123"
    assert links.link_kind("https://www.eventbrite.com/b/local/music", "Music", page) == "link"
    assert links.link_kind("https://www.eventbrite.com/e/other-456", "", "https://org.example/events") == "register"
    assert links.link_kind("https://members.techcouncil.example/Events/Register/1", "Learn More", "https://techcouncil.example/") == "register"


def test_a_listing_pages_many_buttons_stay_out_of_the_box():
    many = [{"url": f"https://e{i}.eventbrite.com", "text": "Register Now", "kind": "register", "in": "page"} for i in range(5)]
    listing = SimpleNamespace(text="Register for our events.", links=many)
    assert links.story_action_links([listing]) == []
    one = SimpleNamespace(text="Register for the breakfast.", links=many[:1])
    assert [x["url"] for x in links.story_action_links([one])] == ["https://e0.eventbrite.com"]
