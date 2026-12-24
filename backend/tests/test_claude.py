"""Claude (paid, optional): the spend it records and the monthly limit, web research, reading a story's pictures, and
writing and checking AI picture prompts. A fake client stands in for the Anthropic API: nothing here is billed."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.models import ClaudeUsage, GeneratedArticle, RawArticle
from app.services import claude
from tests.test_news_card import _draft_with_photo, _png


def _usage(i=1000, o=200, searches=0, fetches=0):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0,
                           server_tool_use=SimpleNamespace(web_search_requests=searches, web_fetch_requests=fetches))


def _text(text, citations=()):
    return SimpleNamespace(type="text", text=text, citations=list(citations))


def _reply(content, stop="end_turn", usage=None, model="claude-opus-5-5"):
    return SimpleNamespace(content=content, stop_reason=stop, usage=usage or _usage(), model=model, container=None)


class FakeClaude:
    """Answers each request with the next reply in the list, and keeps what was asked."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.asked: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.asked.append({**kw, "messages": list(kw["messages"])})
        return self.replies.pop(0)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-test")


def _fake(monkeypatch, replies) -> FakeClaude:
    fake = FakeClaude(replies)
    monkeypatch.setattr(claude, "_client", lambda: fake)
    return fake


def test_without_a_key_claude_is_off_and_says_why(api, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    status = api.get("/api/settings/claude").json()
    assert status["configured"] is False and "ANTHROPIC_API_KEY" in status["blocked"]
    a, _ = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/claude/research")
    assert r.status_code == 409 and "isn't set up" in r.json()["detail"]


def test_spend_is_recorded_and_the_monthly_limit_stops_claude(api, db, monkeypatch, key):
    fake = _fake(monkeypatch, [_reply([_text("Claude is connected.")], usage=_usage(i=20, o=10))])
    r = api.post("/api/settings/claude/test")
    assert r.status_code == 200 and r.json()["answer"] == "Claude is connected."
    assert fake.asked[0]["fallbacks"] == "default" and fake.asked[0]["model"] == "claude-opus-5-5"
    row = db.query(ClaudeUsage).one()
    assert row.feature == "test" and row.cost == pytest.approx((20 * 4 + 10 * 20) / 1_000_000)

    # $3 spent this month (one search included) against a $2 limit: Claude stops, the reason says how to go on.
    db.add(ClaudeUsage(at=datetime.now(timezone.utc), feature="research", model="claude-opus-5-5", cost=3.0, web_searches=1))
    db.commit()
    assert api.put("/api/settings/claude", json={"monthly_limit": 2, "model": "claude-sonnet-5-5"}).status_code == 200
    status = api.get("/api/settings/claude").json()
    assert status["limit"] == 2 and status["model"] == "claude-sonnet-5-5" and status["month_spent"] > 3
    assert "limit is used up" in status["blocked"] and "Settings > Claude" in status["blocked"]
    assert {f["feature"] for f in status["by_feature"]} == {"test", "research"}
    r = api.post("/api/settings/claude/test")
    assert r.status_code == 409 and "limit is used up" in r.json()["detail"]
    assert api.put("/api/settings/claude", json={"model": "gpt-9"}).status_code == 422


def test_a_paused_web_search_is_resumed_and_every_round_is_counted(db, monkeypatch, key):
    fake = _fake(monkeypatch, [
        _reply([SimpleNamespace(type="server_tool_use")], stop="pause_turn", usage=_usage(i=5000, o=100, searches=2)),
        _reply([_text("Done.")], usage=_usage(i=7000, o=300, searches=1, fetches=2)),
    ])
    r, cost, usage = claude.create(db, "research", max_tokens=100, messages=[{"role": "user", "content": "Go"}])
    assert claude.text_of(r) == "Done." and usage["searches"] == 3 and usage["fetches"] == 2
    assert fake.asked[1]["messages"][-1]["role"] == "assistant"  # the paused turn is sent back unchanged, nothing added
    assert cost == pytest.approx((12000 * 4 + 400 * 20) / 1_000_000 + 3 * 0.01)


def test_research_notes_join_the_sources_with_each_fact_and_its_page(api, db, monkeypatch, key):
    notes = ("SAME NEWS ELSEWHERE\n- Acme raised $5 million led by Blue Fund. [https://news.example/acme]\n"
             "ABOUT THE ORGANIZATION OR PROGRAM\n- Acme was founded in 2019 in Baltimore. [https://acme.example/about]\n"
             "WHAT HAPPENS NEXT\n- Hiring 20 people in 2027. [https://acme.example/jobs]\nNOT FOUND\n- Valuation.")
    cite = SimpleNamespace(type="web_search_result_location", url="https://news.example/acme", title="Acme raises $5M")
    _fake(monkeypatch, [_reply([_text(notes, [cite])], usage=_usage(i=30000, o=900, searches=3, fetches=2))])
    a, _ = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/claude/research")
    assert r.status_code == 200, r.text
    research = r.json()["fact_check"]["claude_research"]
    assert research["facts"] == 4 and research["searches"] == 3 and research["pages_opened"] == 2
    assert research["pages"][0] == {"url": "https://news.example/acme", "title": "Acme raises $5M"}
    assert "https://acme.example/about" in [p["url"] for p in research["pages"]]
    note = db.get(RawArticle, research["source_id"])
    assert claude.is_note(note.url) and "Blue Fund" in note.text
    assert note in db.get(GeneratedArticle, a.id).sources
    # Research again: the new notes replace the old ones (one research note per draft).
    _fake(monkeypatch, [_reply([_text("- One more fact. [https://x.example]")])])
    again = api.post(f"/api/articles/{a.id}/claude/research").json()
    notes_now = [s for s in again["sources"] if s["url"].startswith("internal://claude/research/")]
    db.expire_all()  # the API deleted the old note in its own session
    assert len(notes_now) == 1 and db.get(RawArticle, research["source_id"]) is None


def test_reading_pictures_adds_their_text_and_alt_text(api, db, monkeypatch, key):
    answer = {"pictures": [{"number": 1, "text": "Founders Night\nJan 14, 6 PM", "shows": "A flyer for a founders event.",
                            "facts": ["Founders Night is on Jan 14 at 6 p.m."]}]}
    fake = _fake(monkeypatch, [_reply([_text(json.dumps(answer))])])
    a, photo = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/claude/read-pictures")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fact_check"]["picture_reading"]["pictures"][0]["facts"] == ["Founders Night is on Jan 14 at 6 p.m."]
    assert body["image_candidates"][0]["alt"] == "A flyer for a founders event."
    assert any(s["url"].startswith("internal://claude/pictures/") for s in body["sources"])
    sent = fake.asked[0]["messages"][0]["content"]
    assert [b["type"] for b in sent] == ["text", "image", "text"] and fake.asked[0]["output_config"]["format"]["type"] == "json_schema"


def test_no_pictures_to_read_says_so(api, db, monkeypatch, key):
    _fake(monkeypatch, [])
    a = GeneratedArticle(headline="H", slug="h", body_md="T.", status="draft",
                         image_candidates=[{"url": "/api/uploads/" + "f" * 32, "provider": "card"}])
    db.add(a)
    db.commit()
    r = api.post(f"/api/articles/{a.id}/claude/read-pictures")
    assert r.status_code == 502 and "no photos or flyers" in r.json()["detail"]


def test_claude_writes_the_picture_description(api, db, monkeypatch, key):
    fake = _fake(monkeypatch, [_reply([_text(json.dumps({"description": "A sunlit Baltimore lab bench with glassware.",
                                                         "why": "The story is about a lab startup."}))])])
    a, _ = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/claude/picture-prompt")
    assert r.status_code == 200 and r.json()["description"].startswith("A sunlit Baltimore lab") and r.json()["photos_seen"] == 1
    assert "No real person's likeness" in fake.asked[0]["system"]


def test_a_new_ai_picture_is_checked_and_redrawn_once_when_wrong(api, db, monkeypatch, key):
    from app.models import Upload
    from app.services import daily_desk

    drawn = []
    monkeypatch.setattr(daily_desk.image_edit, "generate",
                        lambda description, **k: (drawn.append(description) or _png(64, 64, (200, 30, 30, 255)), "image/png"))
    _fake(monkeypatch, [
        _reply([_text(json.dumps({"ok": False, "problems": ["A logo is on the wall."],
                                  "better_description": "A lab bench, plain walls."}))]),
        _reply([_text(json.dumps({"ok": True, "problems": [], "better_description": ""}))]),
    ])
    a, _ = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/images/generate", json={"description": "A lab bench with a company sign"})
    assert r.status_code == 200, r.text
    first = r.json()["image_candidates"][0]
    assert drawn == ["A lab bench with a company sign", "A lab bench, plain walls."]
    assert first["claude_check"]["ok"] is True and first["claude_check"]["redrawn"] is True
    assert first["claude_check"]["first_problems"] == ["A logo is on the wall."] and first["instruction"] == "A lab bench, plain walls."
    assert db.query(Upload).filter(Upload.filename.like("ai-image%")).count() == 1  # the first try isn't kept

    # Without the check (or without Claude), the picture is made as before.
    r = api.post(f"/api/articles/{a.id}/images/generate", json={"description": "A quiet harbor", "check": False})
    assert "claude_check" not in r.json()["image_candidates"][0]


def test_features_switched_off_in_settings_are_not_used(api, db, monkeypatch, key):
    from app.services import daily_desk

    status = api.get("/api/settings/claude").json()
    tools = lambda st: {f["key"]: f["on"] for f in st["features"] if f["group"] == "tools"}  # noqa: E731
    assert tools(status) == {"research": True, "read_pictures": True, "picture_prompt": True, "picture_check": True}
    assert not any(f["on"] for f in status["features"] if f["group"] == "ai")  # the free AI's jobs start off
    r = api.put("/api/settings/claude", json={"features": {"research": False, "picture_check": False}})
    assert r.status_code == 200
    assert {f["key"]: f["on"] for f in r.json()["features"]}["research"] is False
    assert api.put("/api/settings/claude", json={"features": {"rewrite": True}}).status_code == 422

    fake = _fake(monkeypatch, [])  # no call may reach Claude
    a, _ = _draft_with_photo(db)
    r = api.post(f"/api/articles/{a.id}/claude/research")
    assert r.status_code == 409 and "switched off in Settings > Claude" in r.json()["detail"]
    monkeypatch.setattr(daily_desk.image_edit, "generate", lambda description, **k: (_png(64, 64, (0, 0, 0, 255)), "image/png"))
    r = api.post(f"/api/articles/{a.id}/images/generate", json={"description": "A quiet harbor"})
    assert r.status_code == 200 and "claude_check" not in r.json()["image_candidates"][0]  # made, not checked
    assert fake.asked == []
    # Switched back on, it works again (other switches are kept).
    r = api.put("/api/settings/claude", json={"features": {"research": True}}).json()
    assert tools(r) == {"research": True, "read_pictures": True, "picture_prompt": True, "picture_check": False}


class FreeAI:
    """The free AI in the router: answers every job and counts how often it was asked."""

    name = "gemini"
    last_model = "free-1"

    def __init__(self):
        self.calls = 0

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls += 1
        return '{"by": "free"}'


def test_switched_on_jobs_go_to_claude_first_and_fall_back_to_the_free_ai(api, db, monkeypatch, key, sqlite_session_factory):
    from app.services.llm.router import LLMRouter

    monkeypatch.setattr(claude, "_session", sqlite_session_factory)
    claude._cache.clear()
    free = FreeAI()
    router = LLMRouter({"gemini": free}, {})
    status = api.get("/api/settings/claude").json()
    assert {f["key"]: f["on"] for f in status["features"] if f["group"] == "ai"}["write"] is False  # off until switched on

    # Off: the free AI writes, Claude is never asked.
    fake = _fake(monkeypatch, [])
    assert router.complete_json("writer", "S", "U") == ({"by": "free"}, "gemini:free-1") and fake.asked == []

    # On: Claude writes (JSON asked for in its instructions); the call is recorded under its switch.
    api.put("/api/settings/claude", json={"features": {"write": True}})
    fake = _fake(monkeypatch, [_reply([_text('{"by": "claude"}')])])
    data, model = router.complete_json("writer", "Write.", "Facts.")
    assert data == {"by": "claude"} and model == "claude:claude-opus-5-5" and free.calls == 1
    assert "ONE JSON object" in fake.asked[0]["system"] and fake.asked[0]["output_config"] == {"effort": "medium"}
    assert db.query(ClaudeUsage).filter_by(feature="write").count() == 1
    # Jobs under another switch still use the free AI.
    assert router.complete_json("facts", "S", "U")[1] == "gemini:free-1"

    # Claude declines: the free AI answers instead, nothing breaks.
    _fake(monkeypatch, [_reply([_text("")], stop="refusal")])
    assert router.complete_json("writer", "S", "U")[1] == "gemini:free-1"

    # Monthly limit used up: straight to the free AI.
    api.put("/api/settings/claude", json={"monthly_limit": 0})
    fake = _fake(monkeypatch, [])
    assert router.complete_json("writer", "S", "U")[1] == "gemini:free-1" and fake.asked == []


def test_automatic_news_never_uses_claude(db, monkeypatch, key, sqlite_session_factory):
    """The hourly run uses the free AI even with every switch on; a run an editor starts may use Claude."""
    from app.services import daily_desk, opportunity_story, pipeline

    monkeypatch.setattr("app.db.SessionLocal", sqlite_session_factory)
    monkeypatch.setattr(pipeline, "SessionLocal", sqlite_session_factory)
    claude._cache.clear()
    claude.save_preferences(db, features={k: True for k in claude.SWITCHES})
    db.commit()
    daily_desk.set_auto_news(db, True)
    seen = []

    def step(*a, **k):
        seen.append((claude.task_wants_claude("writer"), claude.feature_reason(db, "write")))
        return {}

    monkeypatch.setattr(daily_desk, "step_scan", lambda *a, **k: {})
    monkeypatch.setattr(daily_desk, "step_write", step)
    monkeypatch.setattr(opportunity_story, "step_cards", lambda *a, **k: {})
    monkeypatch.setattr("app.services.medtech_news.step_scan", lambda *a, **k: {})
    for trigger in ("cron", "auto", "api"):
        seen.clear()
        pipeline.run_pipeline(trigger)
        assert seen and all(not wants and "free AI" in why for wants, why in seen), trigger
        with pytest.raises(claude.ClaudeUnavailable):
            with claude.free_ai_only():
                claude.create(db, "write", messages=[])
    seen.clear()
    pipeline.run_pipeline("manual")
    assert seen and all(wants and why is None for wants, why in seen)
    claude._cache.clear()


def test_model_and_effort_by_default_and_per_feature(api, db, monkeypatch, key):
    status = api.get("/api/settings/claude").json()
    assert status["effort"] == "auto" and [e["id"] for e in status["efforts"]] == ["low", "medium", "high", "xhigh", "max"]

    # Automatic: each job's own effort (the picture description asks for medium).
    fake = _fake(monkeypatch, [_reply([_text(json.dumps({"description": "A harbor at dawn.", "why": "w"}))])])
    a, _ = _draft_with_photo(db)
    api.post(f"/api/articles/{a.id}/claude/picture-prompt")
    assert fake.asked[0]["model"] == "claude-opus-5-5" and fake.asked[0]["output_config"]["effort"] == "medium"

    # A default effort for everything, and one feature on its own model and effort.
    r = api.put("/api/settings/claude", json={"effort": "high", "feature_prefs": {"picture_prompt": {"model": "claude-haiku-5-5", "effort": "low"}}})
    assert r.status_code == 200
    f = next(x for x in r.json()["features"] if x["key"] == "picture_prompt")
    assert (f["model"], f["effort"]) == ("claude-haiku-5-5", "low") and r.json()["effort"] == "high"
    fake = _fake(monkeypatch, [_reply([_text(json.dumps({"description": "A harbor at dawn.", "why": "w"}))], model="claude-haiku-5-5"),
                               _reply([_text("ok")])])
    api.post(f"/api/articles/{a.id}/claude/picture-prompt")
    assert fake.asked[0]["model"] == "claude-haiku-5-5" and fake.asked[0]["output_config"]["effort"] == "low"
    assert "fallbacks" not in fake.asked[0]  # Haiku has no server-side fallback
    api.post("/api/settings/claude/test")  # no choice of its own: the default effort
    assert fake.asked[1]["model"] == "claude-opus-5-5" and fake.asked[1]["output_config"]["effort"] == "high"

    # Back to the default ("" clears a feature's choice; "auto" the default effort); unknown values are refused.
    r = api.put("/api/settings/claude", json={"effort": "auto", "feature_prefs": {"picture_prompt": {"model": "", "effort": ""}}}).json()
    f = next(x for x in r["features"] if x["key"] == "picture_prompt")
    assert (f["model"], f["effort"], r["effort"]) == (None, None, "auto")
    assert api.put("/api/settings/claude", json={"effort": "turbo"}).status_code == 422
    assert api.put("/api/settings/claude", json={"feature_prefs": {"write": {"model": "gpt-9"}}}).status_code == 422
