"""Web search without AI (DuckDuckGo, Bing News, SearXNG, Brave, Tavily, Exa, ddgs) and the web story check."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.models import GeneratedArticle, GeneratedArticleSource, RawArticle, Source
from app.services import web_check, websearch

NOW = datetime(2026, 12, 2, 15, tzinfo=timezone.utc)
HEADLINE = "Ocean Atomics raises $75M seed for floating nuclear reactors"
SAME_PAGE = ("Ocean Atomics, the Maryland startup building floating nuclear reactors, raised $75 million in a seed round "
             "led by Example Ventures. The company will hire 40 engineers. ") * 5
OTHER_PAGE = "Ocean Atomics signed a research agreement with a university lab about reactor safety studies. " * 6


def _hit(url, title="", date=None, snippet=""):
    return websearch.Hit(url=url, title=title, snippet=snippet, published_at=date)


@pytest.fixture
def providers(monkeypatch):
    """Fake providers: set what each returns (a list, or an exception to raise)."""
    answers = {}

    def fake(name):
        def run(query, limit):
            a = answers.get(name, [])
            if isinstance(a, Exception):
                raise a
            return list(a)
        return run

    for name in websearch.PROVIDERS:
        monkeypatch.setitem(websearch.SEARCHERS, name, fake(name))
    s = get_settings()
    monkeypatch.setattr(s, "duckduckgo_enabled", True)
    monkeypatch.setattr(s, "bing_news_enabled", True)
    return answers


# ---- providers on/off and order -----------------------------------------------------------------------------------
def test_providers_need_their_key_or_switch(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "duckduckgo_enabled", True)
    monkeypatch.setattr(s, "brave_api_key", "  ")
    monkeypatch.setattr(s, "exa_api_key", "k")
    monkeypatch.setattr(s, "web_search_providers", "exa, nonsense, duckduckgo")
    on = {p["key"]: p["on"] for p in websearch.status()}
    assert on["duckduckgo"] and on["exa"] and not on["brave"] and not on["searxng"] and not on["ddgs"]
    assert websearch.order()[:2] == ["exa", "duckduckgo"]  # the .env order first, unknown names dropped
    assert set(websearch.order()) == set(websearch.PROVIDERS)


def test_results_are_merged_and_one_failing_provider_is_reported(providers):
    providers["duckduckgo"] = [_hit("https://www.axios.com/a/?utm=x", "Axios story"), _hit("https://b.test/2", "B")]
    providers["bing_news"] = [_hit("https://axios.com/a", "Axios story", NOW), _hit("https://c.test/3", "C", NOW)]
    providers["ddgs"] = RuntimeError("boom")
    res = websearch.search("ocean atomics seed")
    assert res["used"] == ["duckduckgo", "bing_news"]  # ddgs is off
    urls = [h.url for h in res["hits"]]
    assert urls == ["https://www.axios.com/a/?utm=x", "https://b.test/2", "https://c.test/3"]
    assert res["hits"][0].providers == ["duckduckgo", "bing_news"] and res["hits"][0].published_at == NOW  # date from Bing


def test_a_failing_provider_does_not_stop_the_others(providers, monkeypatch):
    monkeypatch.setattr(get_settings(), "exa_api_key", "k")
    providers["exa"] = websearch.SearchError("Exa refused the key (HTTP 401). Check it in .env.")
    providers["bing_news"] = [_hit("https://c.test/3", "C", NOW)]
    res = websearch.search("ocean atomics")
    assert [h.url for h in res["hits"]] == ["https://c.test/3"]
    assert res["errors"] == {"exa": "Exa refused the key (HTTP 401). Check it in .env."}


def test_duckduckgo_html_page_is_read(monkeypatch):
    page = ('<div class="result"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.axios.com'
            '%2F2026%2F12%2F02%2Focean&amp;rut=abc">Ocean Atomics lands <b>$75 million</b></a>'
            '<a class="result__snippet" href="x">Marine <b>nuclear</b> startup</a></div>'
            '<div class="result"><a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Ad</a></div>')

    def fake_get(http, url, headers=None):
        assert url.startswith("https://html.duckduckgo.com/html/?q=ocean+atomics")
        return httpx.Response(200, text=page, request=httpx.Request("GET", url))

    monkeypatch.setattr("app.services.fetch.http.polite_get", fake_get)
    [hit] = websearch._duckduckgo("ocean atomics", 8)
    assert hit.url == "https://www.axios.com/2026/12/02/ocean"
    assert hit.title == "Ocean Atomics lands $75 million" and hit.snippet == "Marine nuclear startup"


def test_key_providers_send_their_key_and_read_dates(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "brave_api_key", "brave-k")
    monkeypatch.setattr(s, "tavily_api_key", "tav-k")
    monkeypatch.setattr(s, "exa_api_key", "exa-k")
    monkeypatch.setattr(s, "searxng_url", "https://searx.test/")
    seen = {}

    def handler(request: httpx.Request):
        host = request.url.host
        seen[host] = request
        if host == "api.search.brave.com":
            body = {"results": [{"url": "https://a.test/1", "title": "A", "page_age": "2026-12-02T10:00:00", "meta_url": {"hostname": "a.test"}}]}
        elif host == "api.tavily.com":
            body = {"results": [{"url": "https://b.test/1", "title": "B", "published_date": "Tue, 02 Dec 2026 10:00:00 GMT"}]}
        elif host == "api.exa.ai":
            body = {"results": [{"url": "https://c.test/1", "title": "C", "publishedDate": "2026-12-02T10:00:00.000Z"}]}
        else:
            body = {"results": [{"url": "https://d.test/1", "title": "D", "publishedDate": "2026-12-02T10:00:00"}]}
        return httpx.Response(200, json=body)

    real = httpx.Client
    monkeypatch.setattr(websearch.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    for name in ("brave", "tavily", "exa", "searxng"):
        [hit] = websearch.SEARCHERS[name]("ocean atomics", 5)
        assert hit.published_at.date() == NOW.date()
    assert seen["api.search.brave.com"].headers["X-Subscription-Token"] == "brave-k"
    assert seen["api.tavily.com"].headers["Authorization"] == "Bearer tav-k"
    assert seen["api.exa.ai"].headers["x-api-key"] == "exa-k"
    assert seen["searx.test"].url.params["format"] == "json"


def test_refused_key_is_a_readable_error(monkeypatch):
    monkeypatch.setattr(get_settings(), "brave_api_key", "bad")
    real = httpx.Client
    monkeypatch.setattr(websearch.httpx, "Client",
                        lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})), **k))
    with pytest.raises(websearch.SearchError, match="Brave Search refused the key"):
        websearch._brave("x y z", 5)


def test_google_through_apify_needs_the_switch_and_a_token(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "apify_token", "tok")
    monkeypatch.setattr(s, "apify_google_enabled", False)
    assert not websearch.configured("apify_google")  # costs credit: off until switched on
    monkeypatch.setattr(s, "apify_google_enabled", True)
    assert websearch.configured("apify_google")
    monkeypatch.setattr(s, "apify_token", "")
    assert not websearch.configured("apify_google")


def test_google_through_apify_reads_results_and_dates_and_skips_a_used_up_token(monkeypatch):
    from app.services import social_posts

    s = get_settings()
    monkeypatch.setattr(s, "apify_token", "empty-tok,good-tok")
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.headers["Authorization"] == "Bearer empty-tok":
            return httpx.Response(402, json={"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "No credit"}})
        return httpx.Response(200, json=[{"searchQuery": {"term": "ocean atomics"}, "organicResults": [
            {"title": "Ocean Atomics raises $75M", "url": "https://www.bizjournals.com/oa", "description": "2 days ago — The Maryland startup raised $75 million."},
            {"title": "Ocean Atomics", "url": "https://oceanatomics.com/news", "description": "Dec 1, 2026 — Our seed round."},
            {"title": "No date", "url": "https://c.test/x", "description": "Plain snippet."},
        ]}])

    real = httpx.Client
    monkeypatch.setattr(social_posts.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    hits = websearch._apify_google("ocean atomics", 5)
    assert [h.url for h in hits] == ["https://www.bizjournals.com/oa", "https://oceanatomics.com/news", "https://c.test/x"]
    assert hits[0].snippet == "The Maryland startup raised $75 million." and hits[0].published_at is not None
    assert hits[1].published_at.date().isoformat() == "2026-12-01"
    assert hits[2].published_at is None
    assert len(seen) == 2  # the used-up token handed over to the next one
    body = seen[1].read().decode()
    assert '"quickDateRange":"m1"' in body.replace(" ", "") and seen[1].url.path.endswith("/run-sync-get-dataset-items")


def test_google_through_apify_explains_when_no_token_works(monkeypatch):
    from app.services import social_posts

    monkeypatch.setattr(get_settings(), "apify_token", "dead")
    real = httpx.Client
    monkeypatch.setattr(social_posts.httpx, "Client",
                        lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})), **k))
    with pytest.raises(websearch.SearchError, match="Google \\(Apify\\): Apify refused the token"):
        websearch._apify_google("x y z", 5)


# ---- judging a page -------------------------------------------------------------------------------------------
def test_numbers_are_written_one_way():
    assert web_check.numbers("$75 million, 75M, 40 percent, 40%, in 2026, 3 days, $1,200") == {"75m", "40%", "1200"}


def test_same_story_another_story_and_an_old_page():
    same = web_check.judge("Ocean Atomics raises $75M", SAME_PAGE, NOW, HEADLINE, NOW, "Ocean Atomics")
    assert same["verdict"] == "same" and same["numbers_found"] == ["75m"]
    other = web_check.judge("Ocean Atomics research deal", OTHER_PAGE, NOW, HEADLINE, NOW, "Ocean Atomics")
    assert other["verdict"] == "different"
    old = web_check.judge("Ocean Atomics raises $75M", SAME_PAGE, NOW - timedelta(days=30), HEADLINE, NOW, None)
    assert old["verdict"] == "different" and "more than 4 days" in old["why"]


def test_check_opens_pages_and_flags_claims_found_nowhere(providers, monkeypatch):
    providers["bing_news"] = [
        _hit("https://own.test/story", "Ocean Atomics raises $75M seed", NOW),  # the draft's own source: not opened
        _hit("https://news.test/same", "Ocean Atomics raises $75M seed for floating reactors", NOW),
        _hit("https://news.test/other", "Ocean Atomics research deal", NOW),
        _hit("https://blocked.test/x", "Ocean Atomics raises $75 million seed", NOW),
        _hit("https://www.linkedin.com/posts/x", "Ocean Atomics raises $75M", NOW),  # social: never opened
    ]
    pages = {"https://news.test/same": ("Ocean Atomics raises $75M", SAME_PAGE, NOW, None),
             "https://news.test/other": ("Research deal", OTHER_PAGE, NOW, None),
             "https://blocked.test/x": ("", "", None, "The site asks programs not to read this page.")}
    opened = []
    monkeypatch.setattr(web_check, "_read", lambda url: opened.append(url) or pages[url])
    draft = "Ocean Atomics raised $75 million, led by Example Ventures. It will hire 40 engineers and 300 interns."
    res = web_check.check(HEADLINE, NOW, "Ocean Atomics", draft_text=draft, source_texts=["Ocean Atomics raised $75M."],
                          own_urls=["https://own.test/story"])
    assert sorted(opened) == ["https://blocked.test/x", "https://news.test/other", "https://news.test/same"]
    verdicts = {p["url"]: p["verdict"] for p in res["pages"]}
    assert verdicts == {"https://news.test/same": "same", "https://news.test/other": "different", "https://blocked.test/x": "unreadable"}
    assert res["same"] == 1 and res["own_found"] is True
    claims = {c["text"]: c for c in res["claims"]}
    assert claims["75m"]["in_sources"] and claims["40"]["on_web"] == 1
    assert not claims["300"]["in_sources"] and claims["300"]["on_web"] == 0
    assert "300" in res["summary"]


def test_no_search_switched_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "bing_news_enabled", False)
    res = web_check.check(HEADLINE, NOW)
    assert res["providers"] == [] and "No web search" in res["note"]


# ---- the API ---------------------------------------------------------------------------------------------------
def _draft(db):
    src = Source(name="Outlet", url="https://outlet.test/rss")
    db.add(src)
    db.flush()
    raw = RawArticle(source_id=src.id, url="https://own.test/story", title=HEADLINE, text=SAME_PAGE, published_at=NOW)
    a = GeneratedArticle(headline="Floating reactor maker lands seed round", slug="s", body_md="Ocean Atomics raised $75 million.",
                         status="draft", fact_check={"verdict": "pass", "unsupported": []})
    db.add_all([raw, a])
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=a.id, raw_article_id=raw.id))
    db.commit()
    return a


def test_web_check_endpoint_saves_the_result_and_recheck_keeps_it(api, db, providers, monkeypatch):
    a = _draft(db)
    providers["bing_news"] = [_hit("https://news.test/same", "Ocean Atomics raises $75M seed", NOW)]
    monkeypatch.setattr(web_check, "_read", lambda url: ("Ocean Atomics raises $75M", SAME_PAGE, NOW, None))
    r = api.post(f"/api/articles/{a.id}/web-check")
    assert r.status_code == 200, r.text
    wc = r.json()["fact_check"]["web_check"]
    assert wc["headline"] == HEADLINE  # the source's real headline is searched, not our rewrite
    assert wc["same"] == 1 and r.json()["fact_check"]["verdict"] == "pass"
    monkeypatch.setattr("app.api.articles.fact_check", lambda db, body, sources, **k: {"verdict": "pass", "unsupported": []})
    again = api.post(f"/api/articles/{a.id}/recheck").json()
    assert again["fact_check"]["web_check"]["same"] == 1


def test_search_again_with_the_editors_own_words_and_chosen_search(api, db, providers, monkeypatch):
    a = _draft(db)
    providers["duckduckgo"] = [_hit("https://ddg.test/x", "Not asked", NOW)]
    providers["bing_news"] = [_hit("https://news.test/same", "Ocean Atomics raises $75M seed", NOW)]
    monkeypatch.setattr(web_check, "_read", lambda url: ("Ocean Atomics raises $75M", SAME_PAGE, NOW, None))
    r = api.post(f"/api/articles/{a.id}/web-check", json={"query": "  Ocean Atomics   seed round ", "providers": ["bing_news"]})
    assert r.status_code == 200, r.text
    wc = r.json()["fact_check"]["web_check"]
    assert wc["query"] == "Ocean Atomics seed round" and wc["providers"] == ["bing_news"]
    assert [p["url"] for p in wc["pages"]] == ["https://news.test/same"]  # DuckDuckGo wasn't asked
    off = api.post(f"/api/articles/{a.id}/web-check", json={"providers": ["apify_google"]})
    assert off.status_code == 409 and "Google (Apify) is not switched on" in off.json()["detail"]
    assert api.post(f"/api/articles/{a.id}/web-check", json={"providers": ["altavista"]}).status_code == 422


def test_a_page_found_on_the_web_is_added_to_the_drafts_sources(api, db, monkeypatch):
    from app.services import picked

    a = _draft(db)

    def fake_store(db_, picks, via_apify=False):
        if "blocked" in picks[0].url:
            return [], [type("Skip", (), {"reason": "the site asks programs not to read this page"})()]
        src = db_.query(Source).first()
        raw = RawArticle(source_id=src.id, url=picks[0].url, title=picks[0].title or "Page", text=SAME_PAGE, status="picked")
        db_.add(raw)
        db_.flush()
        return [raw], []

    monkeypatch.setattr(picked, "store_picks", fake_store)
    r = api.post(f"/api/articles/{a.id}/sources", json={"url": "https://news.test/same", "title": "Ocean Atomics raises $75M"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "https://news.test/same" in [s["url"] for s in body["sources"]]
    assert body["fact_check"]["source_check"]["added_later"] == [
        {"url": "https://news.test/same", "title": "Ocean Atomics raises $75M", "kind": "web"}]
    again = api.post(f"/api/articles/{a.id}/sources", json={"url": "https://news.test/same"})
    assert again.status_code == 409 and "already" in again.json()["detail"]
    blocked = api.post(f"/api/articles/{a.id}/sources", json={"url": "https://blocked.test/x"})
    assert blocked.status_code == 422 and "asks programs not to read" in blocked.json()["detail"]
    assert api.post(f"/api/articles/{a.id}/sources", json={"url": "ftp://nope.test/file"}).status_code == 422


def test_web_check_endpoint_explains_when_every_search_failed(api, db, providers):
    a = _draft(db)
    providers["duckduckgo"] = websearch.SearchError("DuckDuckGo answered HTTP 503.")
    providers["bing_news"] = websearch.SearchError("Bing News answered HTTP 500.")
    r = api.post(f"/api/articles/{a.id}/web-check")
    assert r.status_code == 502 and "DuckDuckGo answered HTTP 503." in r.json()["detail"]


def test_google_panel_searches_the_story_and_keeps_the_top_results(api, db, monkeypatch):
    a = _draft(db)
    s = get_settings()
    monkeypatch.setattr(s, "apify_google_enabled", False)
    off = api.post(f"/api/articles/{a.id}/google")
    assert off.status_code == 409 and "APIFY_GOOGLE_ENABLED" in off.json()["detail"]

    monkeypatch.setattr(s, "apify_google_enabled", True)
    monkeypatch.setattr(s, "apify_token", "tok")
    asked = []

    def google(query, limit):
        asked.append(query)
        return [_hit(f"https://www.news{i}.test/oa", f"Ocean Atomics story {i}", NOW if i == 0 else None, "Snippet.")
                for i in range(7)]

    monkeypatch.setattr(websearch, "_apify_google", google)
    r = api.post(f"/api/articles/{a.id}/google")
    assert r.status_code == 200, r.text
    g = r.json()["fact_check"]["google"]
    assert asked[0].startswith("Ocean Atomics")  # the source's headline, not our rewrite
    assert len(g["results"]) == 7 and g["results"][0]["outlet"] == "news0.test" and g["results"][0]["published_at"]
    assert g["results"][1]["published_at"] is None and g["searched_at"]

    api.post(f"/api/articles/{a.id}/google", json={"query": "  floating   reactor seed "})
    api.post(f"/api/articles/{a.id}/google")  # searching again repeats the editor's last words
    assert asked[1:] == ["floating reactor seed", "floating reactor seed"]
    assert api.post(f"/api/articles/{a.id}/google", json={"query": "x"}).status_code == 422

    monkeypatch.setattr("app.api.articles.fact_check", lambda db, body, sources, **k: {"verdict": "pass", "unsupported": []})
    assert api.post(f"/api/articles/{a.id}/recheck").json()["fact_check"]["google"]["query"] == "floating reactor seed"

    def broken(query, limit):
        raise websearch.SearchError("Google (Apify) took more than 120 seconds.")

    monkeypatch.setattr(websearch, "_apify_google", broken)
    r = api.post(f"/api/articles/{a.id}/google")
    assert r.status_code == 502 and "120 seconds" in r.json()["detail"]


def test_settings_list_and_test_providers(api, providers):
    r = api.get("/api/settings/web-search").json()
    assert [p["key"] for p in r["providers"]][:3] == ["apify_google", "duckduckgo", "bing_news"]  # Google first by default
    providers["bing_news"] = [_hit("https://c.test/3", "C", NOW)]
    t = api.post("/api/settings/web-search/test", json={"query": "ocean atomics", "provider": "bing_news"}).json()
    assert t["used"] == ["bing_news"] and t["hits"][0]["published_at"] == NOW.isoformat()
    assert api.post("/api/settings/web-search/test", json={"query": "ocean atomics", "provider": "brave"}).status_code == 409


def test_same_story_pages_photos_are_offered_not_chosen(api, db, providers, monkeypatch):
    a = _draft(db)
    a.image_candidates = [{"url": "https://api.test/api/uploads/c", "provider": "card", "safe": True, "credit": "Potomac24"}]
    a.image_url = "https://api.test/api/uploads/c"
    db.commit()
    providers["bing_news"] = [
        _hit("https://news.test/same", "Ocean Atomics raises $75M seed", NOW),
        _hit("https://news.test/other", "Ocean Atomics research deal", NOW),
    ]
    pages = {"https://news.test/same": ("Ocean Atomics raises $75M", SAME_PAGE, NOW, None, "https://news.test/photo.jpg"),
             "https://news.test/other": ("Research deal", OTHER_PAGE, NOW, None, "https://news.test/lab.jpg")}
    monkeypatch.setattr(web_check, "_read", lambda url: pages[url])
    body = api.post(f"/api/articles/{a.id}/web-check").json()
    assert body["fact_check"]["web_check"]["photos_added"] == 1
    cands = body["image_candidates"]
    assert [c["provider"] for c in cands] == ["coverage", "card"]  # before the card, only the same story's photo
    assert cands[0]["url"] == "https://news.test/photo.jpg" and cands[0]["safe"] is False  # rights to confirm
    assert body["image_url"] == "https://api.test/api/uploads/c"  # the editor chooses
    again = api.post(f"/api/articles/{a.id}/web-check").json()
    assert again["fact_check"]["web_check"]["photos_added"] == 0


def _png(w, h) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


def test_a_picture_is_added_from_a_link_to_it_or_to_its_page(api, db, monkeypatch):
    from app.services import image_edit

    a = _draft(db)
    web = {"https://cdn.test/big.png": _png(1200, 800), "https://cdn.test/icon.png": _png(64, 64),
           "https://news.test/story": b'<html><head><meta property="og:image" content="/img/hero.png"></head></html>',
           "https://news.test/img/hero.png": _png(1000, 600), "https://news.test/nophoto": b"<html><p>Text</p></html>"}
    monkeypatch.setattr(image_edit, "download", lambda url: web[url])
    r = api.post(f"/api/articles/{a.id}/images/link", json={"url": "https://cdn.test/big.png", "credit": "Photo: TEDCO"})
    assert r.status_code == 200, r.text
    assert r.json()["image_url"] == "https://cdn.test/big.png" and r.json()["image_credit"] == "Photo: TEDCO"
    page = api.post(f"/api/articles/{a.id}/images/link", json={"url": "https://news.test/story"}).json()
    c = next(c for c in page["image_candidates"] if c["url"] == "https://news.test/img/hero.png")
    assert c["provider"] == "link" and c["link"] == "https://news.test/story" and c["credit"] == "Photo: news.test" and not c["safe"]
    small = api.post(f"/api/articles/{a.id}/images/link", json={"url": "https://cdn.test/icon.png"})
    assert small.status_code == 422 and "too small" in small.json()["detail"]
    none = api.post(f"/api/articles/{a.id}/images/link", json={"url": "https://news.test/nophoto"})
    assert none.status_code == 422 and "no main photo" in none.json()["detail"]
