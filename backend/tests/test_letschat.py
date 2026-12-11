"""Test chat (/letschat): options never leak keys; auto falls through failing keys; errors list every attempt."""

from app.services.llm import letschat


def _fake_keys(monkeypatch, table):
    monkeypatch.setattr(
        letschat, "_keys", lambda p: [letschat.Key(i, f"secret-{p}-{i}-abcdefgh", f"…{i}") for i in range(table.get(p, 0))]
    )


def test_auto_skips_failing_keys_and_reports_them(api, monkeypatch):
    _fake_keys(monkeypatch, {"gemini": 2, "groq": 1})
    seen = []

    def gemini(key, model, system, messages, temperature):
        seen.append(("gemini", key.index, [m["role"] for m in messages]))
        raise RuntimeError("429 quota")

    def groq(key, model, system, messages, temperature):
        seen.append(("groq", key.index, [m["role"] for m in messages]))
        return "hello there", model

    monkeypatch.setitem(letschat.CALLS, "gemini", gemini)
    monkeypatch.setitem(letschat.CALLS, "groq", groq)
    monkeypatch.setattr(letschat, "_count_call", lambda *a: None)

    r = api.post(
        "/api/letschat",
        json={"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}, {"role": "user", "content": "again"}]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "hello there" and body["provider"] == "groq"
    assert [s[:2] for s in seen] == [("gemini", 0), ("gemini", 1), ("groq", 0)]
    assert seen[-1][2] == ["user", "assistant", "user"]  # whole conversation is sent
    errors = [a["provider"] for a in body["attempts"]]
    assert errors == ["gemini", "gemini"]  # groq answered before the Gemini web API (last) was needed


def test_one_key_failure_is_readable(api, monkeypatch):
    _fake_keys(monkeypatch, {"groq": 2})

    def groq(key, model, system, messages, temperature):
        raise RuntimeError("invalid_api_key")

    monkeypatch.setitem(letschat.CALLS, "groq", groq)
    r = api.post("/api/letschat", json={"messages": [{"role": "user", "content": "hi"}], "provider": "groq", "key_index": 1})
    assert r.status_code == 502
    detail = r.json()["detail"]
    assert "invalid_api_key" in detail["message"]
    assert len(detail["attempts"]) == 1 and detail["attempts"][0]["key"].startswith("Key #2")


def test_options_hide_keys(api, monkeypatch):
    _fake_keys(monkeypatch, {"groq": 1})
    r = api.get("/api/letschat/options")
    assert r.status_code == 200
    assert "secret-" not in r.text
    groq = next(p for p in r.json() if p["id"] == "groq")
    assert groq["configured"] and groq["keys"][0]["label"].startswith("Key #1")


def test_last_message_must_be_user(api):
    r = api.post("/api/letschat", json={"messages": [{"role": "assistant", "content": "hi"}]})
    assert r.status_code == 422


def test_models_merged_over_keys_and_grouped(api, monkeypatch):
    _fake_keys(monkeypatch, {"groq": 2})
    letschat._MODEL_CACHE.clear()

    def groq_list(key):
        if key.index == 0:
            return [{"id": "whisper-large-v3", "label": "w", "group": letschat._group("whisper-large-v3")}]
        return [{"id": "openai/gpt-oss-120b", "label": "g", "group": "chat"}, {"id": "whisper-large-v3", "label": "w", "group": "special"}]

    monkeypatch.setitem(letschat.LISTS, "groq", groq_list)
    r = api.get("/api/letschat/models", params={"provider": "groq"})
    assert r.status_code == 200
    models = r.json()["models"]
    assert [(m["id"], m["group"], m["keys"]) for m in models] == [
        ("openai/gpt-oss-120b", "chat", [1]),
        ("whisper-large-v3", "special", [0, 1]),
    ]
    letschat._MODEL_CACHE.clear()
