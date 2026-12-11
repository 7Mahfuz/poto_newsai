import json

import httpx
import pytest

from app.config import Settings
from app.services.llm import gemini_web
from app.services.llm import router as router_mod
from app.services.llm.gemini_web import GeminiWebProvider
from app.services.llm.router import LLMRouter, RateLimited


def _settings(**kw) -> Settings:
    base = dict(_env_file=None, gemini_web_url="https://web.example/v1/", gemini_web_key="sk-gemini-test")
    base.update(kw)
    return Settings(**base)


def _provider(monkeypatch, handler, **kw) -> GeminiWebProvider:
    monkeypatch.setattr(gemini_web, "get_settings", lambda: _settings(**kw))
    return GeminiWebProvider(http=httpx.Client(transport=httpx.MockTransport(handler)))


def _reply(content: str, model: str = "gemini") -> httpx.Response:
    return httpx.Response(200, json={"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]})


def test_not_available_without_url_or_key(monkeypatch):
    assert not _provider(monkeypatch, lambda r: _reply("x"), gemini_web_key="").available()
    assert not _provider(monkeypatch, lambda r: _reply("x"), gemini_web_url="").available()


def test_sends_openai_style_request_and_returns_content(monkeypatch):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return _reply('```json\n{"ok": true}\n```', model="gemini-flash")

    p = _provider(monkeypatch, handler)
    out = p.complete("sys", "user", model_tier="fast", json_mode=True, temperature=0.1)
    assert out.startswith("```json")
    assert seen["url"] == "https://web.example/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-gemini-test"
    assert seen["body"]["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert "temperature" not in seen["body"]  # the web API refuses or ignores it
    assert p.last_model == "gemini-flash"


@pytest.mark.parametrize("status,min_rest", [(401, 3000), (503, 500), (429, 50)])
def test_unavailable_statuses_bench_the_key(monkeypatch, status, min_rest):
    p = _provider(monkeypatch, lambda r: httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(RateLimited):
        p.complete("s", "u", model_tier="fast", json_mode=True, temperature=0)
    assert p.pool.all_resting()
    assert p.pool.status()[0]["cooling_down_s"] >= min_rest


def test_network_error_benches_the_key(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("down")

    p = _provider(monkeypatch, handler)
    with pytest.raises(RateLimited):
        p.complete("s", "u", model_tier="fast", json_mode=True, temperature=0)
    assert p.pool.status()[0]["cooling_down_s"] >= 200


class _Fallback:
    name = "groq"
    last_model = "fallback-model"

    def __init__(self):
        self.calls = 0

    def available(self):
        return True

    def complete(self, *a, **kw):
        self.calls += 1
        return '{"from": "fallback"}'


def test_router_uses_web_api_first_then_falls_back_without_waiting(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "Missing or wrong API key.", "code": "invalid_api_key"}})

    web = _provider(monkeypatch, handler)
    fallback = _Fallback()
    sleeps = []
    monkeypatch.setattr(router_mod.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setitem(router_mod.ROUTES, "facts", router_mod.Route(["gemini_web", "groq"], "fast", 0.1))
    router = LLMRouter({"gemini_web": web, "groq": fallback}, limiters={})

    data, used = router.complete_json("facts", "s", "u")
    assert data == {"from": "fallback"} and used == "groq:fallback-model"
    assert sleeps == []  # benched for an hour: no pointless 4 s / 8 s retries
    # The key stays benched, so the next task skips the web API without calling it again.
    router.complete_json("facts", "s", "u")
    assert calls["n"] == 1 and fallback.calls == 2


class _Down(_Fallback):
    def complete(self, *a, **kw):
        raise RuntimeError("503 unavailable")


def test_router_tries_the_web_api_last(monkeypatch):
    web = _provider(monkeypatch, lambda r: _reply('{"from": "web"}'))
    fast = _Fallback()
    router = LLMRouter({"gemini_web": web, "groq": fast}, limiters={})
    _, used = router.complete_json("writer", "s", "u")
    assert used == "groq:fallback-model"  # the official API answered: the web API isn't asked
    router = LLMRouter({"gemini_web": web, "groq": _Down()}, limiters={})
    data, used = router.complete_json("writer", "s", "u")
    assert data == {"from": "web"} and used == "gemini_web:gemini"  # the others failed: the web API is the last resort


def test_routes_put_web_api_last():
    """The own Gemini web API is the last resort: it is often slow, and was holding up every task."""
    from app.services.llm.router import ROUTES

    assert all(r.providers[-1] == "gemini_web" for r in ROUTES.values())
