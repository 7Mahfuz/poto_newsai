import json

import pytest

from app.services import originality
from app.services.cluster import best_match
from app.services.embeddings import cosine, hashed_embedding
from app.services.fetch.rss import looks_like_feed, parse_feed
from app.services.llm.router import LLMError, LLMRouter, RateLimited, parse_json
from app.services.writer import _clean_article, slugify

RSS = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>Test Feed</title>
<item><title>Senate passes &amp; signs budget bill</title><link>https://ex.com/2026/11/budget</link>
<description>&lt;p&gt;The Senate voted 52-48.&lt;/p&gt;</description>
<pubDate>Tue, 24 Nov 2026 14:00:00 GMT</pubDate>
<media:content url="https://ex.com/img.jpg" medium="image"/></item>
<item><title></title><link>https://ex.com/no-title</link></item>
</channel></rss>"""


def test_parse_feed():
    title, items = parse_feed(RSS)
    assert title == "Test Feed"
    assert len(items) == 1  # entry without a title is skipped
    it = items[0]
    assert it.title == "Senate passes & signs budget bill"
    assert it.summary == "The Senate voted 52-48."
    assert it.image_url == "https://ex.com/img.jpg"
    assert it.published_at.year == 2026
    assert looks_like_feed(RSS) and not looks_like_feed(b"<html><body>hi</body></html>")


SOURCE = (
    "The city council voted on Tuesday to approve a new transit plan that will add twelve bus routes "
    "across the northern districts by the end of next year, officials said in a statement."
)


def test_originality_detects_copying():
    copied = "In other news, " + SOURCE
    score, detail = originality.check(copied, {1: SOURCE})
    assert score < 0.3
    assert detail["per_source"]["1"]["copied_runs"]


def test_originality_passes_original_and_ignores_quotes():
    original = (
        'Twelve new bus routes are coming to the north side. Council members backed the transit '
        'expansion this week, and the mayor said "we will add twelve bus routes across the northern districts" soon.'
    )
    score, detail = originality.check(original, {1: SOURCE})
    assert score > 0.9, detail


def test_hashed_embeddings_group_similar_headlines():
    dim = 768
    a = hashed_embedding("NASA launches Artemis moon rocket from Florida", dim)
    b = hashed_embedding("Artemis moon rocket launches from Florida, NASA says", dim)
    c = hashed_embedding("Federal Reserve holds interest rates steady", dim)
    assert cosine(a, b) > cosine(a, c)
    assert best_match(b, [(1, a), (2, c)], 0.3) == 1
    assert best_match(c, [(1, a)], 0.3) is None


def test_categories_are_normalized_to_fixed_list():
    from app.services.categories import normalize_category

    assert normalize_category("technology") == "Technology"
    assert normalize_category(" U.S. ") == "US"
    assert normalize_category("Economy") == "Business"
    assert normalize_category("Space") == "Science"
    assert normalize_category("something odd") == "General"
    assert normalize_category(None) == "General"


def test_parse_json_handles_fences_and_noise():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"b": [1,2]} hope that helps') == {"b": [1, 2]}


def test_clean_article_filters_unknown_source_ids():
    data = {
        "headline": "Hello",
        "body_md": "Body",
        "tags": ["x"],
        "fact_map": [{"claim": "c", "source_ids": [1, 99, "2", "bad"]}, "junk"],
    }
    out = _clean_article(data, {1, 2})
    assert out["fact_map"] == [{"claim": "c", "source_ids": [1, 2]}]
    assert slugify("Hello, World! 2026") == "hello-world-2026"


class FakeProvider:
    def __init__(self, name, responses):
        self.name, self.responses, self.calls, self.last_model = name, list(responses), 0, "m"

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls += 1
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_router_falls_back_on_rate_limit(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    groq = FakeProvider("groq", [RateLimited("429")] * 3)
    gemini = FakeProvider("gemini", [json.dumps({"ok": True})])
    router = LLMRouter({"groq": groq, "gemini": gemini}, {}, max_attempts=3)
    data, model = router.complete_json("facts", "sys", "user")  # facts prefers groq
    assert data == {"ok": True} and model.startswith("gemini")
    assert groq.calls == 3


def test_router_raises_when_all_fail(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    router = LLMRouter(
        {"groq": FakeProvider("groq", [RuntimeError("boom")]), "gemini": FakeProvider("gemini", [RuntimeError("down")])},
        {},
    )
    with pytest.raises(LLMError):
        router.complete_json("writer", "s", "u")
