"""One-click social pack (from an article) and the Live Event Desk (moments found while an event is recorded)."""

import base64
import json

import pytest

from app.models import DraftJob, GeneratedArticle, WorkspaceItem
from app.services import draft_jobs, live, social, writer
from app.services.llm import speech
from app.services.llm.router import LLMRouter

BODY = (
    "TEDCO invested $500,000 in Treseder AI, a Baltimore startup. "
    '"We are building the network for the next billion devices," said Alexandra Rudow, chief executive of Treseder AI.'
)

PACK = {
    "linkedin": "Big news for Baltimore.\n\nTEDCO invested $500,000 in Treseder AI.\n\nRead more: {link}\n\n#Maryland",
    "x_thread": ["TEDCO invested $500,000 in Treseder AI. " + "x" * 300, "Read more: {link}"],
    "newsletter": {"headline": "TEDCO backs Treseder AI", "blurb": "The Baltimore startup got $500,000."},
    "instagram_caption": "Baltimore startup news. Link in bio.\n\n#Maryland #startups",
    "cards": [
        {"kind": "hook", "title": "TEDCO backs a Baltimore startup", "text": "Treseder AI gets $500,000"},
        {"kind": "number", "title": "Investment", "text": "From TEDCO", "big": "$500K"},
        {"kind": "quote", "title": "", "text": "We are building the network for the next billion devices", "credit": "Alexandra Rudow"},
        {"kind": "quote", "title": "", "text": "We will hire 500 people tomorrow", "credit": "Alexandra Rudow"},
        {"kind": "weird", "title": "", "text": ""},
    ],
    "hashtags": ["Maryland", "#DC tech", "startups", "maryland"],
}


class FakeAI:
    name = "gemini"
    last_model = "fake"

    def __init__(self):
        self.calls = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if "social media editor" in system:
            return json.dumps(PACK)
        if "reporter's assistant at a live event" in system:
            return json.dumps({"moments": [
                {"kind": "announcement", "text": "TEDCO opens a $10M fund for Baltimore founders.", "speaker": "Jane Doe", "why": "new fund", "score": 5},
                {"kind": "quote", "text": "This is the biggest bet we have ever made on Baltimore", "speaker": "Jane Doe", "why": "strong", "score": 4},
                {"kind": "quote", "text": "We will double the money next year", "speaker": "Jane Doe", "why": "made up", "score": 3},
                {"kind": "filler", "text": "Thanks everyone", "score": 1},
            ]})
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        if "senior news editor" in system or "HOUSE STYLE" in user or "transcript" in system.lower():
            ids = [int(p.split(" ")[0]) for p in user.split("SOURCE ")[1:]] or [1]
            if "headline_topic" in system or "extract only what was actually said" in system:
                return json.dumps({"headline_topic": "t", "who": [], "where": None, "when": None, "facts": ["TEDCO opens a $10M fund."], "quotes": [], "category": "Business"})
            return json.dumps({"headline": "TEDCO opens $10M fund", "dek": "d", "body_md": "TEDCO opened a fund.", "summary": "s",
                               "key_points": ["k"], "category": "Business", "tags": ["tedco"], "fact_map": [{"claim": "c", "source_ids": ids}]})
        return json.dumps({"queries": ["office"]})


@pytest.fixture
def fake(monkeypatch):
    f = FakeAI()
    router = LLMRouter({"gemini": f}, {})
    from app.services import transcript

    for mod in (social, live, writer, transcript):
        monkeypatch.setattr(mod, "get_router", lambda: router)
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    return f


def test_social_pack_keeps_x_posts_short_and_quotes_real(api, db, fake):
    a = GeneratedArticle(headline="TEDCO invests in Treseder AI", slug="t", body_md=BODY, status="draft", tags=["tedco"])
    db.add(a)
    db.commit()
    assert api.get(f"/api/articles/{a.id}/social").json() is None
    pack = api.post(f"/api/articles/{a.id}/social", json={"note": "upbeat"}).json()
    first = pack["x_thread"][0]
    assert len(first) <= 280 and first.endswith("…")
    kinds = [c["kind"] for c in pack["cards"]]
    assert kinds == ["hook", "number", "quote", "fact"]  # the invented quote became a plain fact; the empty card is gone
    assert pack["cards"][3]["credit"] == ""
    assert pack["hashtags"] == ["#Maryland", "#DCtech", "#startups"]
    assert "EDITOR NOTE" in fake.calls[-1][1]
    edited = api.patch(f"/api/articles/{a.id}/social", json={"linkedin": "My own post", "x_thread": ["one", " "]}).json()
    assert edited["linkedin"] == "My own post" and edited["x_thread"] == ["one"] and edited["edited"] is True
    assert api.get(f"/api/articles/{a.id}/social").json()["linkedin"] == "My own post"


def test_live_desk_flags_moments_and_writes_the_story(api, fake, monkeypatch, sqlite_session_factory):
    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    ws = api.post("/api/workspaces", json={"title": "TEDCO summit", "event_title": "TEDCO Entrepreneur Expo", "organization": "TEDCO"}).json()
    st = api.post(f"/api/live/{ws['id']}/start", json={"title": "Live: TEDCO Expo"}).json()
    item = st["item_id"]
    assert st["status"] == "transcribing" and st["moments"] == []
    # Starting again carries on with the same recording.
    assert api.post(f"/api/live/{ws['id']}/start", json={}).json()["item_id"] == item

    said = ("[0:01:00] Jane Doe: Good evening. TEDCO opens a $10M fund for Baltimore founders. "
            "This is the biggest bet we have ever made on Baltimore, and we are proud of it.")
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: (said, "groq:whisper"))
    audio = base64.b64encode(b"x" * 2000).decode()
    r = api.post(f"/api/live/{ws['id']}/items/{item}/parts", json={"n": 1, "offset_seconds": 60, "mime_type": "audio/webm", "data_base64": audio}).json()
    assert r["status"] == "transcribing"  # stays open for the next minute
    assert r["new_text"].startswith("[0:01:00] Jane Doe")
    kinds = [(m["kind"], m.get("check")) for m in r["new_moments"]]
    assert kinds == [("announcement", None), ("quote", "exact"), ("claim", "not_found")]
    quote = r["new_moments"][1]
    assert quote["time"] == "0:01:00"

    # Part 2 is still accepted (a finished file would refuse it).
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: ("[0:02:00] Jane Doe: Short.", "groq:whisper"))
    r2 = api.post(f"/api/live/{ws['id']}/items/{item}/parts", json={"n": 2, "offset_seconds": 120, "data_base64": audio}).json()
    assert r2["parts_done"] == 2 and r2["new_moments"] == []  # too little new text to look at

    note = api.post(f"/api/live/{ws['id']}/items/{item}/notes", json={"text": "Governor arrives on stage, announces the fund is open to all Maryland founders.", "at_seconds": 150}).json()
    assert note["new_text"].startswith("[0:02:30] Note:")

    starred = api.patch(f"/api/live/{ws['id']}/items/{item}/moments/{quote['id']}", json={"starred": True}).json()
    assert starred["starred"] is True

    job = api.post(f"/api/live/{ws['id']}/items/{item}/story", json={"tone": "brief"})
    assert job.status_code == 202
    with sqlite_session_factory() as db:
        it = db.get(WorkspaceItem, item)
        assert it.status == "ready" and it.meta["ended_at"]
        j = db.get(DraftJob, job.json()["job_id"])
        assert j.status == "done", j.error
        assert "biggest bet we have ever made" in j.request["note"]
    assert api.post(f"/api/live/{ws['id']}/items/{item}/notes", json={"text": "late"}).status_code == 409


def test_live_moments_survive_a_busy_ai(api, monkeypatch):
    from app.services.llm.router import LLMError

    def busy(*a, **k):
        raise LLMError("All providers failed: rate limited")

    monkeypatch.setattr(live, "find_moments", busy)
    ws = api.post("/api/workspaces", json={"title": "Panel"}).json()
    item = api.post(f"/api/live/{ws['id']}/start", json={}).json()["item_id"]
    r = api.post(f"/api/live/{ws['id']}/items/{item}/notes", json={"text": "A long enough note about a new accelerator program for founders."}).json()
    assert r["moments_error"] and "transcript is safe" in r["moments_error"]
    assert "accelerator" in r["text"]


def test_social_pack_picture_original_or_ai(api, db, fake, monkeypatch):
    from app.services import daily_desk, image_edit

    photo = "https://news.example.com/photo.jpg"
    a = GeneratedArticle(headline="TEDCO invests in Treseder AI", slug="t", body_md=BODY, status="draft", tags=["tedco"],
                         image_url=photo, image_credit="Example News",
                         image_candidates=[{"url": photo, "credit": "Example News", "provider": "source", "outlet": "Example News"}])
    db.add(a)
    db.commit()
    pack = api.post(f"/api/articles/{a.id}/social", json={}).json()
    assert pack["image"] == {"kind": "original", "url": photo, "credit": "Example News"}  # starts with the draft's photo

    jpeg = b"\xff\xd8\xff" + b"0" * 50
    monkeypatch.setattr(daily_desk, "photo_bytes", lambda db, url: jpeg)
    monkeypatch.setattr(image_edit, "available", lambda: True)
    monkeypatch.setattr(image_edit, "recreate", lambda data, about="": (jpeg, "image/jpeg"))
    pack = api.post(f"/api/articles/{a.id}/social/image", json={"kind": "ai"}).json()
    assert pack["image"]["kind"] == "ai" and "/api/uploads/" in pack["image"]["url"]
    assert "Example News" in pack["image"]["credit"]  # a remake still credits the photo it came from
    db.refresh(a)
    assert any(c["url"] == pack["image"]["url"] for c in a.image_candidates)  # also in the Image panel
    assert a.image_url == photo  # the draft's own picture is left alone

    # A new version of the pack keeps the chosen picture.
    assert api.post(f"/api/articles/{a.id}/social", json={}).json()["image"]["kind"] == "ai"

    r = api.get(f"/api/articles/{a.id}/social/photo", params={"url": photo})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    # Only the draft's own pictures are fetched, never any address.
    assert api.get(f"/api/articles/{a.id}/social/photo", params={"url": "https://evil.example/x.jpg"}).status_code == 404

    assert api.post(f"/api/articles/{a.id}/social/image", json={"kind": "original"}).json()["image"]["kind"] == "original"
    a.image_url = None
    db.commit()
    r = api.post(f"/api/articles/{a.id}/social/image", json={"kind": "original"})
    assert r.status_code == 409 and "Image panel" in r.json()["detail"]
