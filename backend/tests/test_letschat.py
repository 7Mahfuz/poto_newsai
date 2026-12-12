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


def test_free_gateways_can_be_picked_and_cloudflare_is_only_for_pictures(api, monkeypatch):
    _fake_keys(monkeypatch, {"openrouter": 1})
    monkeypatch.setitem(letschat.CALLS, "openrouter", lambda k, m, s, msgs, t: ("hi from openrouter", m))
    monkeypatch.setattr(letschat, "_count_call", lambda *a: None)
    r = api.post("/api/letschat", json={"messages": [{"role": "user", "content": "hi"}], "provider": "openrouter", "model": "x:free"})
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "hi from openrouter"

    assert "cloudflare" not in letschat.ORDER and "cloudflare" not in letschat.CALLS
    r = api.post("/api/letschat", json={"messages": [{"role": "user", "content": "hi"}], "provider": "cloudflare"})
    assert r.status_code == 422


def test_picture_mode_makes_a_cloudflare_picture(api, monkeypatch):
    from app.services import image_edit

    seen = {}

    def fake_generate(description, shape="wide", text=None):
        seen.update(description=description, shape=shape, text=text)
        return b"\x89PNG fake", "image/png"  # not a real image: fit_shape leaves it as it is

    monkeypatch.setattr(image_edit, "generate", fake_generate)
    r = api.post("/api/letschat/picture", json={"description": "a yellow school bus", "shape": "square", "text": "Go"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image"].startswith("data:image/png;base64,") and body["shape"] == "square" and body["bytes"] == 9
    assert seen == {"description": "a yellow school bus", "shape": "square", "text": "Go"}


def test_picture_errors_are_plain_and_bad_shapes_refused(api, monkeypatch):
    from app.services import image_edit

    def limit(*a, **kw):
        raise image_edit.ImageEditError("The free daily AI image limit is used up. It resets at 00:00 UTC.")

    monkeypatch.setattr(image_edit, "generate", limit)
    monkeypatch.setattr(image_edit, "available", lambda: True)
    r = api.post("/api/letschat/picture", json={"description": "a bus"})
    assert r.status_code == 502 and "daily AI image limit" in r.json()["detail"]
    assert api.post("/api/letschat/picture", json={"description": "a bus", "shape": "banner"}).status_code == 422

    monkeypatch.setattr(image_edit, "available", lambda: False)
    monkeypatch.setattr(image_edit, "pool_status", lambda: [])
    assert api.get("/api/letschat/picture").json()["available"] is False


def test_square_shape_is_a_square_picture():
    from app.services import image_edit

    assert image_edit.SHAPES["square"][1:] == ("1024", "1024")


def test_fit_shape_crops_square_pictures_to_the_chosen_shape():
    import io

    from PIL import Image

    from app.services import image_edit

    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), "red").save(buf, "PNG")
    square = buf.getvalue()
    wide, ctype = image_edit.fit_shape(square, "image/png", "wide")
    assert Image.open(io.BytesIO(wide)).size == (1024, 576) and ctype == "image/jpeg"
    tall, _ = image_edit.fit_shape(square, "image/png", "portrait")
    assert Image.open(io.BytesIO(tall)).size == (768, 1024)
    assert image_edit.fit_shape(square, "image/png", "square") == (square, "image/png")  # already square
