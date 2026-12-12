import json

import httpx
import pytest

from app.config import Settings
from app.services.llm import openai_compat
from app.services.llm.openai_compat import FreeModelProvider, OpenAICompatProvider, OpenRouterProvider
from app.services.llm.router import ROUTES, LLMError, RateLimited


def _reply(content: str, model: str = "m") -> httpx.Response:
    return httpx.Response(200, json={"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]})


def _provider(handler, keys=("k1", "k2"), fast=("m1", "m2"), smart=("s1",)) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        "test", "https://gw.example/v1/", list(keys), 30, list(fast), list(smart), 30,
        headers={"X-Title": "NewsAI"}, http=httpx.Client(transport=httpx.MockTransport(handler)),
    )  # fmt: skip


def _call(p, tier="fast", json_mode=True):
    return p.complete("sys", "user", model_tier=tier, json_mode=json_mode, temperature=0.2)


def test_every_route_tries_the_free_gateways_before_the_own_web_api():
    for task, route in ROUTES.items():
        assert route.providers[-5:] == ["freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], task


def test_sends_openai_style_request(monkeypatch):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["title"] = request.headers["x-title"]
        seen["body"] = json.loads(request.content)
        return _reply('{"ok": true}', model="m1-served")

    p = _provider(handler)
    assert _call(p) == '{"ok": true}'
    assert seen["url"] == "https://gw.example/v1/chat/completions"
    assert seen["auth"] == "Bearer k1"
    assert seen["title"] == "NewsAI"
    assert seen["body"]["model"] == "m1"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert p.last_model == "m1-served"


def test_smart_tier_uses_smart_models():
    models = []

    def handler(request):
        models.append(json.loads(request.content)["model"])
        return _reply("hi")

    _call(_provider(handler), tier="smart", json_mode=False)
    assert models == ["s1"]


def test_busy_model_upstream_moves_to_next_model_on_same_key():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.headers["authorization"], body["model"]))
        if body["model"] == "m1":
            return httpx.Response(429, json={"error": {"message": "Provider returned error", "metadata": {
                "raw": "m1 is temporarily rate-limited upstream", "provider_name": "Google AI Studio"}}})  # fmt: skip
        return _reply("from m2", model="m2")

    p = _provider(handler)
    assert _call(p) == "from m2"
    assert calls == [("Bearer k1", "m1"), ("Bearer k1", "m2")]
    assert not p.pool.all_resting()
    assert p.pool.status()[0]["rate_limited"] == 0  # the key itself is fine


def test_empty_answer_and_bad_model_move_to_next_model():
    def handler(request):
        model = json.loads(request.content)["model"]
        if model == "m1":
            return httpx.Response(404, json={"error": {"message": "No endpoints found for m1"}})
        return _reply("") if model == "m2" else _reply("ok")

    p = _provider(handler, fast=("m1", "m2", "m3"))
    assert _call(p) == "ok"


def test_daily_limit_benches_key_for_an_hour_and_rotates():
    calls = []

    def handler(request):
        key = request.headers["authorization"]
        calls.append(key)
        if key == "Bearer k1":
            return httpx.Response(429, json={"error": {"message": "Rate limit exceeded: free-models-per-day"}})
        return _reply("from k2")

    p = _provider(handler)
    assert _call(p) == "from k2"
    assert calls == ["Bearer k1", "Bearer k2"]
    assert p.pool.status()[0]["cooling_down_s"] >= 3000


@pytest.mark.parametrize("status,min_rest", [(401, 3000), (402, 20000)])
def test_refused_or_out_of_credit_keys_rest_and_router_falls_back(status, min_rest):
    p = _provider(lambda r: httpx.Response(status, json={"error": {"message": "nope"}}), keys=("only",))
    with pytest.raises(RateLimited):
        _call(p)
    assert p.pool.all_resting()
    assert p.pool.status()[0]["cooling_down_s"] >= min_rest


def test_slow_model_moves_to_next_model_without_benching_key():
    def handler(request):
        if json.loads(request.content)["model"] == "m1":
            raise httpx.ReadTimeout("model hung")
        return _reply("from m2")

    p = _provider(handler, keys=("only",))
    assert _call(p) == "from m2"
    assert not p.pool.all_resting()


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ConnectTimeout("down")])
def test_network_error_benches_key(error):
    def handler(request):
        raise error

    p = _provider(handler, keys=("only",))
    with pytest.raises(RateLimited):
        _call(p)
    assert p.pool.status()[0]["cooling_down_s"] >= 250


def test_every_model_failing_raises_llm_error_without_benching_key():
    p = _provider(lambda r: httpx.Response(503, json={"error": {"message": "upstream down"}}), keys=("only",))
    with pytest.raises(LLMError, match="every test model failed"):
        _call(p)
    assert not p.pool.all_resting()


def test_factories_read_settings(monkeypatch):
    s = Settings(
        _env_file=None,
        freemodel_api_key="fm_a",
        freemodel_api_keys="fm_b, fm_a",
        openrouter_api_keys="sk-or-1,sk-or-2",
        openrouter_models_fast="x:free",
    )
    monkeypatch.setattr(openai_compat, "get_settings", lambda: s)
    fm, orr = FreeModelProvider(), OpenRouterProvider()
    assert [slot.key for slot in fm.pool.slots] == ["fm_a", "fm_b"]
    assert fm.base_url == "https://freemodel.in/v1"
    assert fm.models["smart"][0] == "claude-haiku-5.5"
    assert len(orr.pool) == 2 and orr.base_url == "https://openrouter.ai/api/v1"
    assert orr.models["fast"] == ["x:free"]


def test_not_available_without_keys(monkeypatch):
    monkeypatch.setattr(openai_compat, "get_settings", lambda: Settings(_env_file=None))
    assert not FreeModelProvider().available()
    assert not OpenRouterProvider().available()


class _Fake:
    def __init__(self, configured: bool):
        self.configured = configured

    def available(self):
        return self.configured

    def complete(self, *a, **kw):
        raise RuntimeError("provider down")


def test_failure_message_hides_unconfigured_providers_unless_none_is_set_up():
    from app.services.llm.router import LLMRouter

    names = ROUTES["writer"].providers
    one_set_up = LLMRouter({n: _Fake(n == "gemini") for n in names}, {})
    with pytest.raises(LLMError) as e:
        one_set_up.complete_text("writer", "s", "u")
    assert "provider down" in str(e.value) and "not configured" not in str(e.value)

    none_set_up = LLMRouter({n: _Fake(False) for n in names}, {})
    with pytest.raises(LLMError) as e:
        none_set_up.complete_text("writer", "s", "u")
    assert str(e.value).count("not configured") == len(names)


def test_paid_model_refusal_moves_to_next_model_without_benching_key():
    def handler(request):
        if json.loads(request.content)["model"] == "m1":
            return httpx.Response(403, json={"error": {"message": "Claude Sonnet 5.5 is a paid model. Plans start at $1.49"}})
        return _reply("from m2")

    p = _provider(handler, keys=("only",))
    assert _call(p) == "from m2"
    assert not p.pool.all_resting()


def test_bynara_out_of_credit_rests_key_for_an_hour(monkeypatch):
    s = Settings(_env_file=None, bynara_api_keys="sk-nry-a")
    monkeypatch.setattr(openai_compat, "get_settings", lambda: s)
    msg = {"error": {"type": "rate_limited", "message": "Insufficient credits. Please top up your balance and try again in a few minutes."}}
    p = openai_compat.BynaraProvider(http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429, json=msg))))
    assert p.base_url == "https://router.bynara.id/v1" and p.models["fast"][0] == "muse-ember-1.1-free"
    with pytest.raises(RateLimited):
        _call(p)
    assert p.pool.status()[0]["cooling_down_s"] >= 3000


def test_tokenharbor_uses_only_free_models_by_default(monkeypatch):
    monkeypatch.setattr(openai_compat, "get_settings", lambda: Settings(_env_file=None, tokenharbor_api_keys="thk_live_a"))
    p = openai_compat.TokenHarborProvider()
    assert p.base_url == "https://tokenharbor.ai/v1" and len(p.pool) == 1
    assert all(m.endswith(":free") for tier in ("fast", "smart") for m in p.models[tier])
