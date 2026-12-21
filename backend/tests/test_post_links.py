"""A post's links become the story: LinkedIn short links are opened, linked PDF reports are read, sites that turn the
app away are read through Apify, and the draft combines the post, the report and the program page (the client's
TEDCO DefTech article: 49 companies, $78 million, jobs, taxes and background all came from the linked report)."""

import json

import httpx
import pytest

from app.config import get_settings
from app.models import DeskItem, GeneratedArticle, RawArticle
from app.services import daily_desk, picked, social_posts, writer
from app.services.extract import Extracted, extract_response, is_document
from app.services.fetch import apify_reader
from app.services.fetch.http import Blocked
from tests.test_social_posts import NOW, Draft, _post_item, _write, apify  # noqa: F401 - apify is a fixture

REPORT_URL = "https://www.tedcomd.com/sites/default/files/2026-11/Sage%20DefTech%20Impact%20Study.pdf"
PROGRAM_URL = "https://www.tedcomd.com/deftech"
POST = (
    "TEDCO's DefTech Impact Report highlights the program's continued impact on Maryland's innovation ecosystem:\n\n"
    "▪️ 49 member companies supported\n▪️ More than $78 million in funding secured with program support\n\n"
    "Through a collaboration between TEDCO and the Maryland Department of Commerce, DefTech continues to support "
    "technology commercialization and entrepreneurial growth across the state.\n\n"
    "🔗 View the full impact report: https://lnkd.in/e8G8u8fY \n\n🔗 Learn more about DefTech: https://lnkd.in/e5HHb7Vx"
)
REPORT_TEXT = ("[Page 1]\nDefTech Program Impact Report. Reporting Period: November 30, 2024 - May 31, 2026. "
               "Members secured more than $34 million in SBIR/STTR funding and $9.3 million in venture capital. " * 6)
PROGRAM_TEXT = ("The Maryland Defense Technology Commercialization Center (DefTech) is a joint initiative between TEDCO "
                "and the Maryland Department of Commerce that connects businesses to the federal labs. " * 4)
INTERSTITIAL = """<html><body><h1>This link will take you to a page that's not on LinkedIn</h1>
<a class="artdeco-button" data-tracking-control-name="external_url_click" data-tracking-will-navigate href="{url}">{url}</a>
<a data-tracking-control-name="learn_more_click" href="https://www.linkedin.com/help/linkedin/answer/a1341680">Learn more</a>
</body></html>"""


def _pdf(text: str, title: str | None = "DefTech Impact Study") -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    if title:
        pdf.set_title(title)
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 5, text)
    return bytes(pdf.output())


# ---- LinkedIn short links ------------------------------------------------------------------------------------
def _lnkd(routes: dict[str, httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda r: routes.get(str(r.url), httpx.Response(404))))


@pytest.fixture
def real_resolve(monkeypatch):
    """The real resolve_short (tests stub it out by default), with an empty memory."""
    import importlib

    fresh = importlib.reload(importlib.import_module("app.services.social_posts")).resolve_short
    monkeypatch.setattr(social_posts, "resolve_short", fresh)
    monkeypatch.setattr(social_posts, "_short_cache", {})
    return fresh


def test_short_link_page_names_the_real_address(real_resolve):
    http = _lnkd({"https://lnkd.in/a": httpx.Response(200, text=INTERSTITIAL.format(url=REPORT_URL))})
    assert real_resolve("https://lnkd.in/a", http) == REPORT_URL


def test_short_link_redirect_is_followed_but_not_back_to_linkedin(real_resolve):
    http = _lnkd({
        "https://lnkd.in/r": httpx.Response(301, headers={"location": PROGRAM_URL}),
        "https://lnkd.in/li": httpx.Response(302, headers={"location": "https://www.linkedin.com/feed/update/1"}),
    })
    assert real_resolve("https://lnkd.in/r", http) == PROGRAM_URL
    assert real_resolve("https://lnkd.in/li", http) is None


def test_post_links_open_short_links_in_order_and_remember_them(monkeypatch):
    real = {"https://lnkd.in/e8G8u8fY": REPORT_URL, "https://lnkd.in/e5HHb7Vx": PROGRAM_URL}
    opened = []
    monkeypatch.setattr(social_posts, "resolve_short", lambda url, http: opened.append(url) or real[url])
    monkeypatch.setattr(social_posts.time, "sleep", lambda s: None)
    note = {"text": POST, "links": [], "short_links": list(real)}
    assert social_posts.expand_links(note)
    assert note["links"] == [REPORT_URL, PROGRAM_URL]
    assert note["short_map"] == real
    assert not social_posts.expand_links(note) and len(opened) == 2  # never opened twice
    # The post's text says which link is which; the source text and links show the real addresses.
    assert [x["url"] for x in social_posts.post_link_list(note)] == [REPORT_URL, PROGRAM_URL]


def test_short_link_lnkd_in_could_not_reach_is_tried_again_later(monkeypatch):
    def down(url, http):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(social_posts, "resolve_short", down)
    note = {"text": POST, "links": [], "short_links": ["https://lnkd.in/e8G8u8fY"]}
    social_posts.expand_links(note)
    assert note["short_map"] == {} and note["links"] == []


# ---- PDF reports -------------------------------------------------------------------------------------------------
def test_linked_pdf_report_is_read_as_a_document():
    data = _pdf("DefTech Program Impact Report. 49 member companies secured more than $78 million in funding. " * 8)
    doc = extract_response(data, "application/pdf", REPORT_URL)
    assert doc is not None and is_document(doc.text) and "$78 million" in doc.text
    assert doc.title == "DefTech Impact Study" and doc.published_at is not None


def test_pdf_without_a_title_is_named_after_its_file():
    doc = extract_response(_pdf("Findings of the study. " * 30, title=None), None, REPORT_URL)  # no content type: %PDF
    assert doc.title == "Sage DefTech Impact Study"


def test_report_fact_sheet_reads_more_of_it_and_asks_for_every_finding(db, monkeypatch):
    from app.models import Source

    src = Source(name="tedcomd.com", type="manual", url="internal://picked/tedcomd", active=False)
    db.add(src)
    db.flush()
    raw = RawArticle(source_id=src.id, url=REPORT_URL, title="DefTech Impact Study", text="[Page 1]\n" + "x" * 30000)
    db.add(raw)
    db.flush()
    asked = {}

    class Router:
        def complete_json(self, task, system, user):
            asked["user"] = user
            return {"facts": ["f"]}, "m"

    monkeypatch.setattr(writer, "get_router", lambda: Router())
    writer.extract_facts(db, raw)
    assert writer.DOCUMENT_ASK in asked["user"]
    assert asked["user"].count("x") >= writer.MAX_DOCUMENT_CHARS - 10


# ---- Sites that turn the app away: Apify ---------------------------------------------------------------------
def test_blocked_page_is_read_through_apify_only_when_asked(db, monkeypatch):
    def blocked(url, http):
        raise Blocked("www.tedcomd.com refused the request (HTTP 403).")

    asked = []
    monkeypatch.setattr(picked, "fetch_and_extract", blocked)
    monkeypatch.setattr(apify_reader, "read", lambda urls: asked.append(urls) or (
        {PROGRAM_URL: Extracted(text=PROGRAM_TEXT, title="DefTech", author=None, published_at=None, image_url=None)}, None))
    pick = picked.Pick(url=PROGRAM_URL, title="", outlet="tedcomd.com")
    found, skipped = picked.store_picks(db, [pick])
    assert not found and not asked and "HTTP" not in skipped[0].reason  # not asked: skipped as before
    found, skipped = picked.store_picks(db, [pick, picked.Pick(url=REPORT_URL, title="", outlet="tedcomd.com")], via_apify=True)
    assert asked == [[PROGRAM_URL, REPORT_URL]]  # one Apify run for every blocked page
    assert [r.url for r in found] == [PROGRAM_URL] and found[0].title == "DefTech"
    assert skipped[0].url == REPORT_URL and "through Apify didn't work either" in skipped[0].reason


def test_apify_reader_tries_plain_downloads_then_a_browser_for_what_is_still_refused(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "apify_token", "tok")
    monkeypatch.setattr(s, "apify_reader_enabled", True)
    report = _pdf("DefTech Program Impact Report. 49 member companies secured more than $78 million. " * 8)
    page = f"<html><head><title>DefTech</title></head><body><article><h1>DefTech</h1><p>{PROGRAM_TEXT}</p></article></body></html>"
    runs = []
    datasets = {
        # 1. plain downloads: the PDF comes through, Cloudflare refuses the page
        "ds0": [{"url": REPORT_URL, "crawl": {"httpStatusCode": 200, "contentType": "application/pdf"},
                 "fileUrl": "https://api.apify.com/v2/key-value-stores/kv/records/file.pdf?signature=x"},
                {"url": PROGRAM_URL, "crawl": {"httpStatusCode": 403}}],
        # 2. a browser from residential addresses, for the page only
        "ds1": [{"url": PROGRAM_URL, "crawl": {"httpStatusCode": 200, "contentType": "text/html"}, "html": page}],
    }

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST" and r.url.path.endswith("/runs"):
            runs.append({"actor": r.url.path.split("/acts/")[1].split("/")[0], "params": dict(r.url.params), "body": json.loads(r.content)})
            return httpx.Response(201, json={"data": {"id": "run", "status": "SUCCEEDED", "defaultDatasetId": f"ds{len(runs) - 1}"}})
        if r.url.path.startswith("/v2/datasets/"):
            return httpx.Response(200, json=datasets[r.url.path.split("/")[3]])
        if r.url.path == "/v2/key-value-stores/kv/records/file.pdf":
            return httpx.Response(200, content=report, headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    monkeypatch.setattr(social_posts, "_apify", lambda token=None: httpx.Client(transport=httpx.MockTransport(handler)))
    import importlib

    real_read = importlib.reload(importlib.import_module("app.services.fetch.apify_reader")).read
    read, error = real_read([REPORT_URL, PROGRAM_URL])
    assert error is None and set(read) == {REPORT_URL, PROGRAM_URL}
    assert is_document(read[REPORT_URL].text) and "$78 million" in read[REPORT_URL].text
    assert "joint initiative" in read[PROGRAM_URL].text
    first, second = runs
    assert first["actor"] == "apify~website-content-crawler" and first["params"]["timeout"] == "240"
    assert first["body"]["crawlerType"] == "cheerio" and first["params"]["memory"] == "1024"
    assert "apifyProxyGroups" not in first["body"]["proxyConfiguration"]  # ordinary addresses: cheap
    assert first["body"]["saveFiles"] and first["body"]["maxCrawlDepth"] == 0
    assert [u["url"] for u in second["body"]["startUrls"]] == [PROGRAM_URL]  # only what is still missing
    assert second["body"]["crawlerType"].startswith("playwright")
    assert second["body"]["proxyConfiguration"]["apifyProxyGroups"] == ["RESIDENTIAL"]


# ---- The draft ---------------------------------------------------------------------------------------------------
def _linked_pages(monkeypatch, read: list):
    real = {"https://lnkd.in/e8G8u8fY": REPORT_URL, "https://lnkd.in/e5HHb7Vx": PROGRAM_URL}
    monkeypatch.setattr(social_posts, "resolve_short", lambda url, http: real.get(url))
    monkeypatch.setattr(social_posts.time, "sleep", lambda s: None)
    texts = {REPORT_URL: ("DefTech Impact Study", REPORT_TEXT), PROGRAM_URL: ("DefTech", PROGRAM_TEXT)}

    def fake(db_, picks, via_apify=False):
        read.append(([p.url for p in picks], via_apify))
        out = []
        for pick in picks:
            title, text = texts[pick.url]
            src = social_posts._source_for(db_, pick)
            out.append(RawArticle(source_id=src.id, url=pick.url, title=pick.title or title, text=text, status="picked"))
            db_.add(out[-1])
        db_.flush()
        return out, []

    monkeypatch.setattr(social_posts, "store_picks", fake)
    roles = {"DefTech Impact Study": ("story", "The full report the post highlights."),
             "DefTech": ("background", "The program's own page.")}
    monkeypatch.setattr(social_posts, "ai_linked_role", lambda post_text, when, page, kind="POST": roles[page.title])


def test_post_report_and_program_page_become_one_report_story(db, apify, monkeypatch):
    item = _post_item(db, apify, POST)
    assert item.extra["post"]["links"] == [] and len(item.extra["post"]["short_links"]) == 2
    read = []
    _linked_pages(monkeypatch, read)
    used = _write(db, monkeypatch, item)
    # Both links were read in one go, blocked ones through Apify; the report first, the program page, then the post.
    assert read == [([REPORT_URL, PROGRAM_URL], True)]
    assert [s.url for s in used["sources"]] == [REPORT_URL, PROGRAM_URL, item.url]
    program = used["sources"][1]
    note = used["note"]
    assert social_posts.COMBINE_NOTE in note and social_posts.REPORT_NOTE in note
    assert f"SOURCE {program.id} describes the organization or program in general" in note
    assert note.endswith(social_posts.NO_PLATFORM_NOTE)  # still never names LinkedIn or the website
    sc = used["gen"].fact_check["source_check"]
    assert [(r["url"], r["short"], r["outcome"]) for r in sc["post_links"]] == [
        (REPORT_URL, "https://lnkd.in/e8G8u8fY", "used"), (PROGRAM_URL, "https://lnkd.in/e5HHb7Vx", "background")]
    assert sc["post_links"][0]["document"] and sc["background"] == [PROGRAM_URL]
    # The real addresses are kept with the post: a rewrite doesn't open lnkd.in again.
    db.refresh(item)
    assert item.extra["post"]["links"] == [REPORT_URL, PROGRAM_URL]


def test_rewrite_of_an_older_post_draft_reads_the_report_it_missed(db, apify, monkeypatch):
    item = _post_item(db, apify, POST)
    post = social_posts.post_source(db, item.extra["post"], item.org_name, item.title)
    gen = GeneratedArticle(headline="H", slug="h", body_md="b", status="draft", fact_check={"verdict": "pass"})
    gen.sources.append(post)
    db.add(gen)
    db.flush()
    item.article_id = gen.id
    db.commit()
    read = []
    _linked_pages(monkeypatch, read)
    added = social_posts.read_links_for_draft(db, gen)
    assert [r.url for r in added] == [REPORT_URL, PROGRAM_URL]
    assert {s.url for s in gen.sources} == {item.url, REPORT_URL, PROGRAM_URL}
    sc = gen.fact_check["source_check"]
    assert sc["background"] == [PROGRAM_URL] and len(sc["post_links"]) == 2
    note = social_posts.style_note(list(gen.sources), p24=True, background=sc["background"])
    assert social_posts.REPORT_NOTE in note and "describes the organization or program" in note
    # A second rewrite reads nothing again (no second Apify run for links already tried).
    assert social_posts.read_links_for_draft(db, gen) == [] and len(read) == 1


def test_rewrite_of_a_draft_not_made_from_a_post_reads_nothing(db):
    gen = GeneratedArticle(headline="H", slug="h2", body_md="b", status="draft")
    db.add(gen)
    db.commit()
    assert social_posts.read_links_for_draft(db, gen) == []
    assert db.query(DeskItem).count() == 0


# ---- The same for Facebook, website stories and news sites ------------------------------------------------------
def test_facebook_redirect_links_are_unwrapped():
    wrapped = "https://l.facebook.com/l.php?u=https%3A%2F%2Fwww.tedcomd.com%2Fdeftech&h=AUCr&s=1"
    assert social_posts.unwrap(wrapped) == PROGRAM_URL
    item = {"url": "https://www.facebook.com/MDTEDCO/posts/1", "text": "Learn more about DefTech", "time": NOW.isoformat(),
            "textReferences": [{"url": wrapped}]}
    assert social_posts.from_facebook(item, [])["links"] == [PROGRAM_URL]


def _article(db, links, url="https://www.tedcomd.com/press-release/deftech-impact-report"):
    from app.models import Source

    src = Source(name="tedcomd.com", type="manual", url="internal://picked/tedcomd.com", active=False)
    db.add(src)
    db.flush()
    raw = RawArticle(source_id=src.id, url=url, title="DefTech Impact Report Highlights Strong Outcomes",
                     text="TEDCO released the DefTech impact report. " * 20, links=links, published_at=NOW, status="picked")
    raw.source = src
    db.add(raw)
    db.flush()
    return raw


def test_only_an_articles_own_documents_are_followed(db):
    page = _article(db, [
        {"url": "https://www.tedcomd.com/apply", "text": "Apply now", "kind": "apply"},  # the action box's
        {"url": "https://www.tedcomd.com/about/board", "text": "Board of Directors", "kind": "link"},
        {"url": REPORT_URL, "text": "Sage DefTech Impact Study", "kind": "link"},  # a PDF
        {"url": PROGRAM_URL, "text": "Learn more about DefTech", "kind": "link"},
        {"url": "https://www.linkedin.com/company/tedcomd", "text": "Read the full report on LinkedIn", "kind": "link"},
        {"url": "https://www.tedcomd.com/news/other", "text": "Read the full report", "kind": "link", "in": "page"},
    ])
    assert social_posts.linked_documents(page) == [REPORT_URL, PROGRAM_URL]


def test_website_story_is_written_from_its_page_its_report_and_its_program_page(db, monkeypatch):
    page_url = "https://www.tedcomd.com/press-release/deftech-impact-report"
    item = DeskItem(url=page_url, title="DefTech Impact Report Highlights Strong Outcomes", title_key="deftech", org_name="TEDCO",
                    org_id="tedco", channel="news", section="news", published_at=NOW, status="queued")
    db.add(item)
    db.commit()
    asked = []

    def own_page(db_, picks, via_apify=False):
        asked.append(via_apify)
        return [_article(db_, [{"url": REPORT_URL, "text": "Read the full impact report", "kind": "link"},
                               {"url": PROGRAM_URL, "text": "Learn more about DefTech", "kind": "link"}], url=picks[0].url)], []

    monkeypatch.setattr(daily_desk, "store_picks", own_page)
    read = []
    _linked_pages(monkeypatch, read)
    used = _write(db, monkeypatch, item)
    assert asked == [True]  # the story's own page too is read through Apify if its site blocks the app
    assert read == [([REPORT_URL, PROGRAM_URL], True)]
    assert [s.url for s in used["sources"]] == [page_url, REPORT_URL, PROGRAM_URL]
    assert social_posts.REPORT_NOTE in used["note"] and "describes the organization or program" in used["note"]
    sc = used["gen"].fact_check["source_check"]
    assert [(r["url"], r["outcome"]) for r in sc["post_links"]] == [(REPORT_URL, "used"), (PROGRAM_URL, "background")]


def test_web_check_reads_same_story_pages_that_block_the_app_through_apify(monkeypatch):
    from app.services import web_check, websearch

    title = "DefTech Impact Report Highlights Strong Economic and Commercialization Outcomes"
    hits = [websearch.Hit(url="https://technical.ly/deftech-report", title=title, published_at=NOW),
            websearch.Hit(url="https://example.com/soups", title="Ten soups for winter", published_at=NOW)]
    blocked = (("", "", None, "The site refused us (HTTP 403)."))
    read = []
    monkeypatch.setattr(apify_reader, "configured", lambda: True)
    monkeypatch.setattr(apify_reader, "read", lambda urls: read.append(urls) or ({urls[0]: Extracted(
        text=f"{title}. TEDCO's DefTech program helped 49 Maryland companies. " * 5, title=title, author=None,
        published_at=NOW, image_url=None)}, None))
    pages = web_check._apify_retry([(h, blocked) for h in hits], title, NOW, "TEDCO")
    assert read == [["https://technical.ly/deftech-report"]]  # the unrelated page isn't paid for
    assert pages[0][1][3] is None and "49 Maryland companies" in pages[0][1][1]
    assert pages[1][1] == blocked


def test_post_story_on_a_site_that_blocks_the_app_is_read_through_apify(db, apify, monkeypatch):
    from app.services import websearch
    from tests.test_social_posts import LONG

    item = _post_item(db, apify, LONG)
    monkeypatch.setattr(get_settings(), "desk_web_search", True)
    title = "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems"
    monkeypatch.setattr(websearch, "search", lambda q, limit=None, providers=None: {"query": q, "used": ["apify_google"], "errors": {}, "hits": [
        websearch.Hit(url="https://technical.ly/space-phoenix", title=title, published_at=NOW)]})
    calls = []

    def fake(db_, picks, via_apify=False):
        calls.append(via_apify)
        if not via_apify:
            return [], [picked.Skipped(picks[0].url, picks[0].title, "couldn't open the page (Blocked)")]
        src = social_posts._source_for(db_, picks[0])
        raw = RawArticle(source_id=src.id, url=picks[0].url, title=title, text=LONG + " Read by Apify.", published_at=NOW, status="picked")
        db_.add(raw)
        db_.flush()
        return [raw], []

    monkeypatch.setattr(social_posts, "store_picks", fake)
    used = _write(db, monkeypatch, item)
    assert calls == [False, True]
    assert [s.url for s in used["sources"]] == ["https://technical.ly/space-phoenix", item.url]
    sc = used["gen"].fact_check["source_check"]
    assert sc["on_web"] == [{"url": "https://technical.ly/space-phoenix", "title": title, "readable": True}]


def test_a_page_apify_read_is_not_paid_for_again(monkeypatch):
    import importlib

    reader = importlib.reload(importlib.import_module("app.services.fetch.apify_reader"))
    monkeypatch.setattr(reader, "configured", lambda: True)
    runs = []
    page = f"<html><head><title>DefTech</title></head><body><article><h1>DefTech</h1><p>{PROGRAM_TEXT}</p></article></body></html>"
    raw = (page.encode(), "text/html; charset=utf-8")
    monkeypatch.setattr(reader, "_run", lambda http, urls, *a: runs.append(urls) or {u: raw for u in urls})
    monkeypatch.setattr(social_posts, "tokens", lambda: ["tok"])
    monkeypatch.setattr(social_posts, "_apify", lambda token=None: httpx.Client())
    assert "joint initiative" in reader.read([PROGRAM_URL])[0][PROGRAM_URL].text
    assert "joint initiative" in reader.read([PROGRAM_URL, PROGRAM_URL + "/"])[0][PROGRAM_URL].text
    assert reader.fetch_page(PROGRAM_URL) == raw
    assert runs == [[PROGRAM_URL]]
