"""Settings: the order of the AI providers and the web searches, saved in the database and used at once."""

import pytest

from app.config import get_settings
from app.services import provider_prefs, websearch
from app.services.llm import router as router_mod
from app.services.llm.router import LLMRouter, Route


class FakeProvider:
    def __init__(self, name, answer='{"ok": true}', fail=None):
        self.name, self.answer, self.fail, self.calls = name, answer, fail, 0

    def available(self):
        return True

    def complete(self, system, user, *, model_tier, json_mode, temperature):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self.answer


def _router(**providers):
    return LLMRouter(providers=providers, limiters={}, max_attempts=1)


# ---- AI order ---------------------------------------------------------------------------------------------------
def test_built_in_order_without_a_saved_choice():
    assert router_mod.route_providers(router_mod.ROUTES["writer"])[:2] == ["gemini", "groq"]
    assert router_mod.route_providers(router_mod.ROUTES["facts"])[:2] == ["groq", "gemini"]


def test_saved_order_applies_to_every_task_of_that_kind_only(api):
    r = api.put("/api/settings/ai-order/smart", json={"order": ["groq", "freemodel"], "off": ["gemini_web"]})
    assert r.status_code == 200
    # the rest of the providers follow in their built-in order; the switched-off one is left out
    assert router_mod.route_providers(router_mod.ROUTES["writer"]) == ["groq", "freemodel", "gemini", "bynara", "tokenharbor", "openrouter"]
    assert router_mod.route_providers(router_mod.ROUTES["factcheck"])[0] == "groq"
    assert router_mod.route_providers(router_mod.ROUTES["facts"])[:2] == ["groq", "gemini"]  # "fast" tasks keep theirs


def test_the_router_asks_the_chosen_provider_first_and_skips_switched_off_ones(api, monkeypatch):
    monkeypatch.setitem(router_mod.ROUTES, "writer", Route(["gemini", "groq", "freemodel"], "smart"))
    api.put("/api/settings/ai-order/smart", json={"order": ["freemodel", "gemini"], "off": ["groq"]})
    gemini, groq, free = FakeProvider("gemini"), FakeProvider("groq"), FakeProvider("freemodel", fail=RuntimeError("down"))
    data, model = _router(gemini=gemini, groq=groq, freemodel=free).complete_json("writer", "s", "u")
    assert data == {"ok": True} and model.startswith("gemini:")
    assert (free.calls, gemini.calls, groq.calls) == (1, 1, 0)  # freemodel first (it failed), gemini next, groq off


def test_ai_order_view_and_validation(api):
    view = api.get("/api/settings/ai-order").json()
    assert [t["key"] for t in view["tiers"]] == ["smart", "fast"]
    smart = view["tiers"][0]
    assert smart["customized"] is False and smart["providers"][0]["key"] == "gemini" and smart["providers"][-1]["key"] == "gemini_web"
    assert all(p["on"] for p in smart["providers"])

    assert api.put("/api/settings/ai-order/smart", json={"order": ["nope"], "off": []}).status_code == 404
    assert api.put("/api/settings/ai-order/other", json={"order": [], "off": []}).status_code == 404
    all_off = [p["key"] for p in smart["providers"]]
    r = api.put("/api/settings/ai-order/smart", json={"order": all_off, "off": all_off})
    assert r.status_code == 409 and "at least one" in r.json()["detail"]

    saved = api.put("/api/settings/ai-order/fast", json={"order": ["openrouter"], "off": ["groq"]}).json()["tiers"][1]
    assert saved["customized"] is True and saved["providers"][0]["key"] == "openrouter"
    assert [p["on"] for p in saved["providers"] if p["key"] == "groq"] == [False]


def test_reset_goes_back_to_the_built_in_order(api):
    api.put("/api/settings/ai-order/smart", json={"order": ["groq"], "off": ["gemini"]})
    view = api.post("/api/settings/ai-order/smart/reset").json()["tiers"][0]
    assert view["customized"] is False and view["providers"][0]["key"] == "gemini" and all(p["on"] for p in view["providers"])
    assert router_mod.route_providers(router_mod.ROUTES["writer"])[0] == "gemini"


def test_a_database_problem_never_stops_an_ai_call(monkeypatch):
    def broken():
        raise RuntimeError("database is down")

    monkeypatch.setattr(provider_prefs, "_read_db", broken)
    provider_prefs.forget()
    assert router_mod.route_providers(router_mod.ROUTES["writer"])[0] == "gemini"


# ---- web search ---------------------------------------------------------------------------------------------------
@pytest.fixture
def search_env(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "duckduckgo_enabled", True)
    monkeypatch.setattr(s, "bing_news_enabled", True)
    monkeypatch.setattr(s, "exa_api_key", "k")


def test_web_search_order_and_switches_are_saved_and_used(api, search_env):
    assert websearch.order()[0] == "duckduckgo" and websearch.configured("duckduckgo")
    r = api.put("/api/settings/web-search", json={"order": ["exa", "bing_news"], "on": {"duckduckgo": False}})
    assert r.status_code == 200 and r.json()["customized"] is True
    assert websearch.order()[:3] == ["exa", "bing_news", "duckduckgo"]  # the rest follow
    assert websearch.configured("exa") and websearch.configured("bing_news") and not websearch.configured("duckduckgo")
    by_key = {p["key"]: p for p in r.json()["providers"]}
    assert by_key["duckduckgo"]["on"] is False and by_key["duckduckgo"]["ready"] is True
    assert by_key["brave"]["on"] is False and by_key["brave"]["ready"] is False  # no key: can't be switched on


def test_a_search_that_is_off_in_env_can_be_switched_on_in_settings_if_it_has_what_it_needs(api, search_env, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "apify_google_enabled", False)
    monkeypatch.setattr(type(s), "apify_tokens", property(lambda self: ["tok"]))
    assert not websearch.configured("apify_google")
    api.put("/api/settings/web-search", json={"order": [], "on": {"apify_google": True}})
    assert websearch.configured("apify_google")
    monkeypatch.setattr(type(s), "apify_tokens", property(lambda self: []))
    assert not websearch.configured("apify_google")  # switched on, but no token: still not usable


def test_web_search_validation_and_reset(api, search_env):
    assert api.put("/api/settings/web-search", json={"order": ["nope"], "on": {}}).status_code == 404
    off = {p: False for p in websearch.PROVIDERS}
    r = api.put("/api/settings/web-search", json={"order": [], "on": off})
    assert r.status_code == 409 and "at least one" in r.json()["detail"]
    assert api.get("/api/settings/web-search").json()["customized"] is False  # nothing was saved

    api.put("/api/settings/web-search", json={"order": ["exa"], "on": {"duckduckgo": False}})
    back = api.post("/api/settings/web-search/reset").json()
    assert back["customized"] is False and websearch.configured("duckduckgo") and websearch.order()[0] == "duckduckgo"


def test_testing_a_search_that_is_off_says_why(api, search_env):
    r = api.post("/api/settings/web-search/test", json={"query": "ocean atomics", "provider": "brave"})
    assert r.status_code == 409 and "key or server is missing" in r.json()["detail"]
    api.put("/api/settings/web-search", json={"order": [], "on": {"duckduckgo": False}})
    r = api.post("/api/settings/web-search/test", json={"query": "ocean atomics", "provider": "duckduckgo"})
    assert r.status_code == 409 and "not switched on" in r.json()["detail"]
