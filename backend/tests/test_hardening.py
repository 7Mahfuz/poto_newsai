"""Regression tests for the security / correctness hardening batch."""

from datetime import timezone
from types import SimpleNamespace

import httpx
import pytest

from app.auth import LoginThrottle, insecure_settings
from app.services import originality
from app.services.embeddings import cosine, weighted_centroid
from app.services.extract import extract_html
from app.services.fetch import http as fetch_http
from app.services.fetch.rss import parse_feed
from app.services.llm.router import parse_json

# ---- SSRF guard -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000/api/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/",
        "http://[::1]/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/x",
    ],
)
def test_private_and_non_http_urls_are_refused(url):
    with pytest.raises(fetch_http.Blocked):
        fetch_http.check_url_allowed(url)


def test_public_ip_is_allowed():
    fetch_http.check_url_allowed("http://93.184.215.14/")  # literal public address: no DNS needed


def test_redirect_to_private_address_is_refused():
    """The guard runs as a request hook, so a public URL redirecting inward is stopped too."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "93.184.215.14":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="secret")

    http = fetch_http.client()
    http._transport = httpx.MockTransport(handler)
    with pytest.raises(fetch_http.Blocked):
        http.get("http://93.184.215.14/feed")
    http.close()


def test_feed_drops_non_http_links():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
    <item><title>Good story here</title><link>https://ex.com/2026/11/good</link></item>
    <item><title>Bad story here</title><link>javascript:alert(1)</link></item>
    </channel></rss>"""
    _, items = parse_feed(rss)
    assert [i.url for i in items] == ["https://ex.com/2026/11/good"]


# ---- Extraction dates --------------------------------------------------------------------------------


def _html_with_date(date: str) -> str:
    body = "<p>" + ("Officials confirmed the new schedule on Tuesday after a long review. " * 12) + "</p>"
    return (
        f'<html><head><title>T</title><meta property="article:published_time" content="{date}"></head>'
        f"<body><article><h1>Headline for the test article</h1>{body}</article></body></html>"
    )


def test_extracted_dates_are_utc_aware():
    ex = extract_html(_html_with_date("2026-11-24"), "https://ex.com/a")
    assert ex is not None and ex.published_at is not None
    assert ex.published_at.tzinfo is not None and ex.published_at.utcoffset() == timezone.utc.utcoffset(None)


# ---- LLM JSON ---------------------------------------------------------------------------------------


def test_parse_json_rejects_non_objects():
    with pytest.raises(ValueError):
        parse_json('["a", "b"]')
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}


# ---- Originality: quote allowance ------------------------------------------------------------------

SOURCE = (
    "The governor signed the measure late on Friday, ending a months-long standoff with lawmakers over "
    "how to fund road repairs across the state's rural counties and small towns. "
) * 3


def test_short_quote_is_still_excluded():
    gen = 'Road money is coming. "We finally got it done," the governor said, after months of talks with lawmakers.'
    text, used = originality.strip_allowed_quotes(gen)
    assert used == 5 and "finally" not in text


def test_quoting_copied_text_does_not_hide_it():
    copied = SOURCE.split(".")[0]
    gen = " ".join(f'"{copied}."' for _ in range(4)) + " Officials said more details would follow next week."
    score, detail = originality.check(gen, {1: SOURCE})
    assert detail["max_overlap"] > 0.5, detail  # the big quoted blocks are compared, not skipped
    assert score < 0.5


# ---- Clustering centroid weight ----------------------------------------------------------------------


def test_weighted_centroid_gives_newcomer_its_fair_share():
    old = [1.0, 0.0]
    new = [0.0, 1.0]
    c = weighted_centroid(old, 9, new)  # 9 articles already in the cluster
    assert cosine(c, old) > 0.99  # barely moves (it moved ~50% before the fix)
    assert cosine(weighted_centroid(old, 1, new), new) == pytest.approx(cosine(weighted_centroid(old, 1, new), old))


# ---- Gemini embedding batches ------------------------------------------------------------------------


def test_gemini_embed_splits_into_batches_of_100(monkeypatch):
    from app.services.llm import gemini

    calls = []

    class FakeModels:
        def embed_content(self, model, contents, config):
            calls.append(len(contents))
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2]) for _ in contents])

    provider = gemini.GeminiProvider.__new__(gemini.GeminiProvider)
    provider.settings = SimpleNamespace(gemini_embedding_model="m", embedding_dim=2)
    provider.pool = None
    monkeypatch.setattr(gemini, "call_with_keys", lambda pool, call, is_rl: call(SimpleNamespace(index=0)))
    provider._client = lambda slot: SimpleNamespace(models=FakeModels())
    out = provider.embed([f"t{i}" for i in range(250)])
    assert calls == [100, 100, 50] and len(out) == 250


# ---- Auth -------------------------------------------------------------------------------------------


def test_insecure_settings_detects_placeholders():
    weak = SimpleNamespace(admin_password="change-me", jwt_secret="dev-secret-change-me")
    assert len(insecure_settings(weak)) == 2
    strong = SimpleNamespace(admin_password="a-long-admin-password", jwt_secret="x" * 40)
    assert insecure_settings(strong) == []


def test_login_throttle_locks_after_repeated_failures():
    t = LoginThrottle(limit=3, window=60)
    for _ in range(3):
        assert t.retry_after("1.2.3.4") == 0
        t.failed("1.2.3.4")
    assert t.retry_after("1.2.3.4") > 0
    assert t.retry_after("5.6.7.8") == 0  # other clients unaffected
    t.succeeded("1.2.3.4")
    assert t.retry_after("1.2.3.4") == 0


def test_login_endpoint_returns_429_when_throttled(api, monkeypatch):
    from app.api import accounts

    monkeypatch.setattr(accounts, "login_throttle", LoginThrottle(limit=2, window=60))
    bad = {"email": "nobody@example.com", "password": "wrong"}
    assert api.post("/api/auth/login", json=bad).status_code == 401
    assert api.post("/api/auth/login", json=bad).status_code == 401
    r = api.post("/api/auth/login", json=bad)
    assert r.status_code == 429 and "Too many failed sign-in attempts" in r.json()["detail"]
    assert int(r.headers["retry-after"]) > 0
