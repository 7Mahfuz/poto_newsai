"""Rewrite with AI: the story's word count, a word range for the rewrite, and reading the web (Google and the other
searches) for pages that tell the same story before rewriting."""

from datetime import datetime, timezone

from app.config import get_settings
from app.models import RawArticle, Source
from app.services import draft_info, picked, web_check, websearch
from tests.test_api_compose import TEXT_A, fake_llm, two_stories  # noqa: F401 - fixtures

# Another outlet's report of the same news: most of the source's opening words, plus a detail of its own.
SAME_PAGE = ("The budget passes: the state legislature approved a budget on Friday that raises school funding by four "
             "percent. The governor's office said the plan takes effect in July. ") * 6
OTHER_PAGE = "A county council debated a new parking garage downtown and a bike lane on Main Street. " * 6


def test_word_count_counts_what_a_reader_sees():
    body = ("The state raised **$1.5 million** for co-founders' schools, up 4%.\n\n"
            "## What's next\n\nRead [the full plan](https://example.org/plan) at https://example.org/x today.\n\n"
            "> **How to get involved**\n> - **Apply:** [Apply for the grant](https://example.org/apply)")
    # The(1) state raised $1.5 million for co-founders' schools, up 4% = 10; What's next = 2; Read the full plan at today = 6
    assert draft_info.word_count(body) == 18
    assert draft_info.word_count("") == 0 and draft_info.word_count(None) == 0


def _compose(api, two_stories):  # noqa: F811
    a, b = two_stories["a"], two_stories["b"]
    return api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).json()


def test_cards_and_drafts_show_their_word_count(api, fake_llm, two_stories):  # noqa: F811
    draft = _compose(api, two_stories)
    assert draft["word_count"] == draft_info.word_count(draft["body_md"]) > 20
    card = api.get("/api/articles").json()["items"][0]
    assert card["word_count"] == draft["word_count"]


def test_rewrite_takes_a_word_range_that_replaces_the_tones_length(api, fake_llm, two_stories):  # noqa: F811
    draft = _compose(api, two_stories)
    r = api.post(f"/api/articles/{draft['id']}/regenerate", json={"tone": "detailed", "min_words": 400, "max_words": 600})
    assert r.status_code == 200, r.text
    asked = fake_llm.writer_inputs[-1]
    assert "between 400 and 600 words" in asked and "900-1,000 words" not in asked
    assert asked.count("LENGTH:") == 1 and "700-800 words" not in asked  # the editor's range, not the default
    assert "GENERAL BACKGROUND" in asked and "Never invent anything about this news" in asked
    only_max = api.post(f"/api/articles/{draft['id']}/regenerate", json={"max_words": 300})
    assert only_max.status_code == 200 and "at most 300 words" in fake_llm.writer_inputs[-1]
    swapped = api.post(f"/api/articles/{draft['id']}/regenerate", json={"min_words": 700, "max_words": 300})
    assert swapped.status_code == 422 and "Swap them" in swapped.text
    assert api.post(f"/api/articles/{draft['id']}/regenerate", json={"min_words": 5}).status_code == 422


def _only_bing(monkeypatch, answers):
    s = get_settings()
    for name, off in (("duckduckgo_enabled", False), ("ddgs_enabled", False), ("apify_google_enabled", False)):
        monkeypatch.setattr(s, name, off)
    monkeypatch.setattr(s, "bing_news_enabled", True)
    for name in websearch.PROVIDERS:
        monkeypatch.setitem(websearch.SEARCHERS, name, lambda q, limit, n=name: list(answers.get(n, [])))


def _fake_store(db_, picks, via_apify=False):
    src = db_.query(Source).first()
    raw = RawArticle(source_id=src.id, url=picks[0].url, title=picks[0].title or "Page", text=SAME_PAGE, status="picked")
    db_.add(raw)
    db_.flush()
    return [raw], []


def test_rewrite_reads_the_same_story_on_the_web_and_writes_from_it(api, db, fake_llm, two_stories, monkeypatch):  # noqa: F811
    draft = _compose(api, two_stories)
    now = datetime.now(timezone.utc)
    _only_bing(monkeypatch, {"bing_news": [
        websearch.Hit(url="https://news.test/same", title="Budget passes with school raise", published_at=now),
        websearch.Hit(url="https://news.test/other", title="Parking garage debate", published_at=now),
    ]})
    pages = {"https://news.test/same": ("Budget passes", SAME_PAGE, now, None),
             "https://news.test/other": ("Parking garage", OTHER_PAGE, now, None),
             "https://google.test/saved": ("Budget passes, schools gain", SAME_PAGE, now, None)}
    opened = []
    monkeypatch.setattr(web_check, "_read", lambda url: opened.append(url) or pages[url])
    monkeypatch.setattr(picked, "store_picks", _fake_store)
    # The editor already searched Google on the Review page: its results are read, Google isn't asked again.
    from app.models import GeneratedArticle

    gen = db.get(GeneratedArticle, draft["id"])
    gen.fact_check = {**(gen.fact_check or {}), "google": {"query": "budget passes", "results": [
        {"url": "https://google.test/saved", "title": "Budget passes, schools gain", "snippet": "", "outlet": "google.test"}]}}
    db.commit()

    r = api.post(f"/api/articles/{draft['id']}/regenerate", json={"tone": "neutral", "use_web": True, "min_words": 400, "max_words": 700})
    assert r.status_code == 200, r.text
    body = r.json()
    urls = [s["url"] for s in body["sources"]]
    assert "https://news.test/same" in urls and "https://google.test/saved" in urls
    assert "https://news.test/other" not in urls  # another story never joins
    assert sorted(opened) == ["https://google.test/saved", "https://news.test/other", "https://news.test/same"]
    wr = body["fact_check"]["web_rewrite"]
    assert {x["url"] for x in wr["added"]} == {"https://news.test/same", "https://google.test/saved"}
    assert wr["google_reused"] is True and wr["same"] == 2
    assert body["fact_check"]["google"]["query"] == "budget passes"  # the rewrite keeps the searches
    assert body["fact_check"]["web_check"]["same"] == 2
    asked = fake_llm.writer_inputs[-1]
    assert asked.count("SOURCE ") == 4 and "between 400 and 700 words" in asked


def test_a_short_headline_never_lets_another_story_in(db, two_stories, monkeypatch):  # noqa: F811
    """ "Budget passes" is too short to judge by: every page has those words. Pages are judged by its opening."""
    from app.models import GeneratedArticle, GeneratedArticleSource

    a = two_stories["a"]
    gen = GeneratedArticle(headline="Schools gain", slug="s", body_md="x", status="draft")
    db.add(gen)
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=a.id))
    db.commit()
    db.refresh(gen)
    now = datetime.now(timezone.utc)
    _only_bing(monkeypatch, {"bing_news": [websearch.Hit(url="https://news.test/other", title="Budget passes", published_at=now)]})
    monkeypatch.setattr(web_check, "_read", lambda url: ("Budget passes", "The county budget passes after a debate on parking. " * 6, now, None))
    res = web_check.for_rewrite(db, gen)
    assert res["pages"][0]["verdict"] == "different" and res["to_add"] == []


def test_rewrite_with_the_web_and_nothing_found_still_rewrites_and_says_so(api, db, fake_llm, two_stories, monkeypatch):  # noqa: F811
    draft = _compose(api, two_stories)
    _only_bing(monkeypatch, {"bing_news": []})
    r = api.post(f"/api/articles/{draft['id']}/regenerate", json={"use_web": True})
    assert r.status_code == 200, r.text
    assert r.json()["fact_check"]["web_rewrite"]["added"] == [] and len(r.json()["sources"]) == 2


def test_rewrite_with_the_web_needs_a_search_switched_on(api, fake_llm, two_stories, monkeypatch):  # noqa: F811
    draft = _compose(api, two_stories)
    s = get_settings()
    for name in ("duckduckgo_enabled", "bing_news_enabled", "ddgs_enabled", "apify_google_enabled"):
        monkeypatch.setattr(s, name, False)
    r = api.post(f"/api/articles/{draft['id']}/regenerate", json={"use_web": True})
    assert r.status_code == 409 and "No web search is switched on" in r.json()["detail"]


def test_a_cluster_drafts_rewrite_keeps_pages_added_to_it(api, db, fake_llm, two_stories, monkeypatch):  # noqa: F811
    from app.services.writer import generate_for_cluster

    c1 = two_stories["c1"]
    gen = generate_for_cluster(db, c1)
    src = db.query(Source).first()
    extra = RawArticle(source_id=src.id, url="https://news.test/extra", title="Budget passes", text=TEXT_A + " More.", status="picked")
    db.add(extra)
    db.flush()
    gen.sources.append(extra)
    db.commit()
    r = api.post(f"/api/articles/{gen.id}/regenerate", json={"tone": "neutral"})
    assert r.status_code == 200, r.text
    assert "https://news.test/extra" in [s["url"] for s in r.json()["sources"]]
