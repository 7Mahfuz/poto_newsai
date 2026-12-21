"""Every page that turns the app away is read through Apify (owner, 2026-12-22: "we need read all blocked pages"):
listing and events pages the scans read, single pages an editor opens, and the hourly run's article pages, all in
one run. Private addresses never are, and an hourly page budget caps what Apify costs."""

import importlib
import threading

import httpx
import pytest

from app.config import get_settings
from app.models import RawArticle, Source
from app.services import pipeline, social_posts
from app.services.extract import Extracted
from app.services.fetch import apify_reader
from app.services.fetch.http import Blocked, NotAllowed, polite_get
from app.services.sources import fetch_source

SITE = "https://www.tedcomd.com"
LISTING = ("<html><head><title>In The News | TEDCO</title></head><body><main>"
           '<a href="/news/2026/12/tedco-invests-in-five-maryland-startups-this-quarter">TEDCO invests in five Maryland '
           'startups this quarter</a><a href="/about/">About TEDCO and its programs in Maryland</a></main></body></html>')
ARTICLE = ("<html><head><title>Startup raises</title></head><body><article><h1>Startup raises</h1><p>"
           + "A Maryland startup raised $2 million from TEDCO's Builder Fund to hire engineers in Columbia. " * 6
           + "</p></article></body></html>")


@pytest.fixture
def quiet_net(monkeypatch):
    """No DNS, robots.txt or pacing: the fake sites answer at once."""
    monkeypatch.setattr("app.services.fetch.http.check_url_allowed", lambda _u: None)
    monkeypatch.setattr("app.services.fetch.http.allowed", lambda _u, _h: True)
    monkeypatch.setattr("app.services.fetch.http.PER_DOMAIN_DELAY", 0)
    monkeypatch.setattr(apify_reader, "configured", lambda: True)
    from app.services.fetch import http as fetch_http

    fetch_http.reset_breakers()


def _refusing(seen: list[str]):
    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.url.path)
        return httpx.Response(403, text="<title>Just a moment...</title>")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_refused_page_is_read_through_apify_only_when_asked(quiet_net, monkeypatch):
    asked = []
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: asked.append(url) or (ARTICLE.encode(), "text/html; charset=utf-8"))
    with _refusing([]) as http:
        with pytest.raises(Blocked):
            polite_get(http, SITE + "/news/a")  # the default: callers that batch (or can't use HTML) handle it
        assert asked == []
        r = polite_get(http, SITE + "/news/a", apify=True)
    assert r.status_code == 200 and "Builder Fund" in r.text and str(r.url) == SITE + "/news/a"
    assert asked == [SITE + "/news/a"]


def test_apify_failing_too_keeps_the_refusal(quiet_net, monkeypatch):
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: None)
    with _refusing([]) as http, pytest.raises(Blocked, match="through Apify didn't work either"):
        polite_get(http, SITE + "/news/a", apify=True)


def test_private_addresses_never_go_to_apify(monkeypatch):
    monkeypatch.setattr(apify_reader, "configured", lambda: True)
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: pytest.fail("a private address went to Apify"))
    with httpx.Client() as http, pytest.raises(NotAllowed):
        polite_get(http, "http://127.0.0.1/admin", apify=True)


def test_a_site_that_refuses_the_app_is_scanned_from_its_page_through_apify(quiet_net, monkeypatch):
    """TEDCO's news page: the app's feed discovery is refused, so the listing page itself comes through Apify
    (feeds and sitemaps can't be read that way)."""
    asked, seen = [], []
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: asked.append(url) or (LISTING.encode(), "text/html"))
    with _refusing(seen) as http:
        res = fetch_source(type="website", url=SITE + "/news", limit=5, http=http)
    assert res.method == "heuristic"
    assert [i.url for i in res.items] == [SITE + "/news/2026/12/tedco-invests-in-five-maryland-startups-this-quarter"]
    assert asked == [SITE + "/news"]
    assert set(seen) == {"/news"}  # no feed paths tried against a site that refuses the app


def test_events_pages_come_through_apify_with_their_scripts(quiet_net, monkeypatch):
    page = ("<html><head><script type='application/ld+json'>{\"@type\":\"Event\",\"name\":\"Pitch Day Baltimore 2027\","
            "\"startDate\":\"2027-02-10T10:00:00-05:00\",\"location\":{\"@type\":\"Place\",\"name\":\"Hub\","
            "\"address\":{\"addressRegion\":\"MD\"}},\"url\":\"https://www.tedcomd.com/events/pitch-day\"}</script>"
            "</head><body></body></html>")
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: (page.encode(), "text/html"))
    with _refusing([]) as http:
        res = fetch_source(type="events", url=SITE + "/events", limit=5, http=http)
    assert [i.title for i in res.items] == ["Pitch Day Baltimore 2027"]


def test_scans_can_still_skip_apify(quiet_net, monkeypatch):
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: pytest.fail("apify=False read through Apify"))
    with _refusing([]) as http, pytest.raises(Blocked):
        fetch_source(type="website", url=SITE + "/news", limit=5, http=http, apify=False)


def test_the_hourly_run_reads_blocked_articles_through_apify_in_one_run(db, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "apify_reader_pipeline_pages", 2)
    monkeypatch.setattr(apify_reader, "configured", lambda: True)
    src = Source(name="TEDCO", url=SITE + "/news")
    db.add(src)
    db.flush()
    urls = [f"{SITE}/news/{n}" for n in ("a", "b", "c")] + ["https://open.example/story"]
    for n, u in enumerate(urls):
        db.add(RawArticle(source_id=src.id, url=u, title=f"Story {n}", feed_summary="Feed summary. " * 20))
    db.commit()

    def fake_fetch(url, http, apify=False):
        assert not apify  # the run batches refusals itself
        if "tedcomd" in url:
            raise Blocked("www.tedcomd.com refused the request (HTTP 403).")
        return Extracted(text="An open site's story. " * 20, title="Open", author=None, published_at=None, image_url=None)

    runs = []

    def fake_read(urls, per_run=8):
        runs.append((list(urls), per_run))
        return {u: Extracted(text=f"Full text of {u}. " * 20, title="T", author=None, published_at=None, image_url=None)
                for u in urls}, None

    monkeypatch.setattr(pipeline, "fetch_and_extract", fake_fetch)
    monkeypatch.setattr(apify_reader, "read", fake_read)
    errors = []
    stats = pipeline.step_extract(db, errors)
    # The newest first: a, b, c are refused; two go to Apify in one run, the third keeps its feed summary.
    assert len(runs) == 1 and len(runs[0][0]) == 2 and runs[0][1] == 2
    assert stats["via_apify"] == 2 and stats["summary_only"] == 1 and stats["extracted"] == 4
    by_url = {a.url: a for a in db.query(RawArticle)}
    for u in runs[0][0]:
        assert by_url[u].text.startswith(f"Full text of {u}")
    missed = next(u for u in urls[:3] if u not in runs[0][0])
    assert by_url[missed].text.startswith("Feed summary")
    assert any("not read through Apify" in e["error"] and "APIFY_READER_PIPELINE_PAGES" in e["error"] for e in errors)


def _fresh_reader(monkeypatch, run):
    reader = importlib.reload(importlib.import_module("app.services.fetch.apify_reader"))
    monkeypatch.setattr(reader, "configured", lambda: True)
    monkeypatch.setattr(reader, "_run", run)
    monkeypatch.setattr(social_posts, "tokens", lambda: ["tok"])
    monkeypatch.setattr(social_posts, "_apify", lambda token=None: httpx.Client())
    return reader


def test_the_hourly_page_budget_caps_what_apify_reads(monkeypatch):
    monkeypatch.setattr(get_settings(), "apify_reader_pages_per_hour", 3)
    runs = []
    raw = (ARTICLE.encode(), "text/html")
    reader = _fresh_reader(monkeypatch, lambda http, urls, *a: runs.append(list(urls)) or {u: raw for u in urls})
    got, error = reader.fetch([f"{SITE}/p{n}" for n in range(5)])
    assert len(got) == 3 and "limit" in error and "APIFY_READER_PAGES_PER_HOUR" in error
    got, error = reader.fetch([f"{SITE}/p{n}" for n in range(3)])  # read already: free, not counted
    assert len(got) == 3 and error is None
    assert reader.fetch([f"{SITE}/q"])[0] == {}  # the hour's budget is spent
    assert sum(len(r) for r in runs) == 3


def test_pages_that_apify_failed_on_are_not_paid_for_again(monkeypatch):
    runs = []
    reader = _fresh_reader(monkeypatch, lambda http, urls, *a: runs.append(list(urls)) or {})
    assert reader.fetch([SITE + "/gone"])[0] == {}
    assert reader.fetch([SITE + "/gone"])[1] == "Apify couldn't read it a few minutes ago either."
    assert len(runs) == 2  # the two passes of the first call only


def test_pages_asked_for_at_the_same_time_share_one_run(monkeypatch):
    runs = []
    raw = (ARTICLE.encode(), "text/html")
    reader = _fresh_reader(monkeypatch, lambda http, urls, *a: runs.append(sorted(urls)) or {u: raw for u in urls})
    monkeypatch.setattr(reader, "GATHER", 0.3)
    urls = [f"{SITE}/news", f"{SITE}/events", "https://other.example/blocked"]
    out = {}
    threads = [threading.Thread(target=lambda u=u: out.__setitem__(u, reader.fetch_page(u))) for u in urls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert out == {u: raw for u in urls}
    assert runs == [sorted(urls)]
