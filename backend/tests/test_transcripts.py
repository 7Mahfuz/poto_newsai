"""Transcript (meeting / program) -> news draft, with optional photos and instructions."""

import base64
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.models import GeneratedArticle, RawArticle, Source
from app.services.llm.router import LLMRouter
from app.services.transcript import clean_transcript, docx_text, split_parts

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SPEECH = (
    "Jane Doe, TEDCO chief executive: Today we are announcing a forty million dollar fund for early stage "
    "companies in western Maryland. Applications open in January and close in March.\n"
    "John Roe, Allegany County commissioner: This will bring jobs to towns that have waited a long time.\n"
)
TRANSCRIPT = SPEECH * 6
BODY = (
    "TEDCO will open a $40 million fund for early-stage companies in western Maryland, its chief executive "
    'said, with applications accepted from January through March. "This will bring jobs," a county commissioner said.'
)


class FakeProvider:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if "ONE PART of a transcript" in system:
            return json.dumps({"facts": ["TEDCO announced a $40 million fund"], "quotes": [], "category": "Business"})
        if "Potomac24, a regional news site" in system:
            ids = [int(part.split(" ")[0]) for part in user.split("SOURCE ")[1:]]
            return json.dumps({
                "headline": "TEDCO opens $40M fund for western Maryland startups", "dek": "d", "body_md": BODY,
                "summary": "s", "key_points": ["k"], "category": "Business", "tags": ["tedco"],
                "fact_map": [{"claim": "$40 million fund", "source_ids": ids}],
            })
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        return json.dumps({"queries": ["startup office"]})

    def systems(self, marker: str) -> list[str]:
        return [u for s, u in self.calls if marker in s]


@pytest.fixture
def fake_llm(monkeypatch):
    from app.services import writer

    fake = FakeProvider()
    monkeypatch.setattr("app.services.transcript.get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [
        {"url": "https://images.example/stock.jpg", "thumb": "", "credit": "Pexels", "link": "", "provider": "pexels", "license": "Pexels", "safe": True}
    ])
    return fake


def _upload(api, data=PNG, name="stage.png"):
    return api.post("/api/uploads", json={"filename": name, "data_base64": base64.b64encode(data).decode()})


# ---- cleaning, splitting, reading files ----------------------------------------------------------------


def test_clean_vtt_keeps_speakers_and_drops_timings():
    vtt = """WEBVTT

NOTE recorded on Zoom

1
00:00:01.000 --> 00:00:04.000
<v Jane Doe>Today we are announcing</v>

2
00:00:04.000 --> 00:00:06.500
<v Jane Doe>a new fund.</v>

00:00:07.000 --> 00:00:09.000
<v John Roe>Great news &amp; welcome.</v>
"""
    assert clean_transcript(vtt) == "Jane Doe: Today we are announcing\nJane Doe: a new fund.\nJohn Roe: Great news & welcome."


def test_clean_srt_rejoins_broken_cue_lines():
    srt = "1\n00:00:01,000 --> 00:00:03,000\nWe approved the budget\n\n2\n00:00:03,000 --> 00:00:05,000\nby a vote of five to two.\n"
    assert clean_transcript(srt) == "We approved the budget by a vote of five to two."


def test_plain_text_is_left_alone():
    assert clean_transcript("Chair: Meeting opened.\n\nClerk: Roll call.") == "Chair: Meeting opened.\n\nClerk: Roll call."


def test_split_parts_respects_size_and_keeps_all_text():
    text = "\n".join(f"Speaker {i}: " + "word " * 30 for i in range(200))
    parts = split_parts(text, size=1000)
    assert all(len(p) <= 1000 for p in parts) and len(parts) > 5
    assert sum(len(p.split()) for p in parts) == len(text.split())


def test_docx_text_reads_paragraphs():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document><w:body><w:p><w:r><w:t>Chair: Welcome &amp; hello.</w:t></w:r></w:p>'
            "<w:p><w:r><w:t>Clerk:</w:t><w:tab/><w:t>Roll call.</w:t></w:r></w:p></w:body></w:document>",
        )
    assert docx_text(buf.getvalue()) == "Chair: Welcome & hello.\nClerk:\tRoll call."


# ---- uploads -------------------------------------------------------------------------------------------


def test_upload_is_stored_and_served_publicly(api, sqlite_session_factory):
    r = _upload(api)
    assert r.status_code == 201, r.text
    up = r.json()
    assert up["content_type"] == "image/png" and up["url"].endswith(f"/api/uploads/{up['id']}")

    # Served without any admin token: build a client that only overrides the database.
    from app.db import get_db
    from app.main import app

    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()

    def _db():
        with sqlite_session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    try:
        g = TestClient(app).get(f"/api/uploads/{up['id']}")
        assert g.status_code == 200 and g.content == PNG and g.headers["content-type"] == "image/png"
        assert TestClient(app).get("/api/uploads/" + "0" * 32).status_code == 404
        # The upload endpoint itself still needs the admin.
        assert TestClient(app).post("/api/uploads", json={"filename": "x", "data_base64": ""}).status_code == 401
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


def test_upload_uses_forwarded_proto_for_the_public_url(api):
    r = api.post("/api/uploads", json={"filename": "a.png", "data_base64": base64.b64encode(PNG).decode()},
                 headers={"x-forwarded-proto": "https", "host": "api.example.com"})
    assert r.json()["url"].startswith("https://api.example.com/api/uploads/")


def test_upload_rejects_non_images_and_bad_base64(api):
    assert _upload(api, data=b"%PDF-1.7 not an image").status_code == 415
    assert api.post("/api/uploads", json={"filename": "x.png", "data_base64": "@@@"}).status_code == 422


# ---- drafting ------------------------------------------------------------------------------------------


def test_draft_from_transcript_end_to_end(api, db, fake_llm):
    up = _upload(api).json()
    r = api.post("/api/transcripts/draft", json={
        "transcript": TRANSCRIPT,
        "title": "TEDCO western Maryland briefing",
        "organization": "TEDCO",
        "event_date": "2026-11-20",
        "instructions": "Focus on what founders need to do to apply.",
        "tone": "brief",
        "photos": [{"upload_id": up["id"], "caption": "Jane Doe announces the fund", "credit": "TEDCO"}],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["headline"].startswith("TEDCO opens $40M fund")
    # The editor's photo leads, ahead of stock results, with their credit.
    assert body["image_url"] == up["url"] and body["image_credit"] == "TEDCO"
    assert [c["provider"] for c in body["image_candidates"]][0] == "upload"
    assert "card" in [c["provider"] for c in body["image_candidates"]]  # the Potomac24 news card is offered too
    assert body["image_candidates"][0]["caption"] == "Jane Doe announces the fund"

    # The transcript prompts were used, with the event, instructions and tone passed through.
    [writer_input] = fake_llm.systems("Potomac24, a regional news site")
    assert "250-350 words" in writer_input and "Focus on what founders need" in writer_input
    event = 'The transcript is from "TEDCO western Maryland briefing" hosted by TEDCO on November 20, 2026.'
    assert json.dumps(event)[1:-1] in writer_input  # inside the JSON fact sheet, so quotes are escaped
    assert all("EVENT:" in u for u in fake_llm.systems("ONE PART of a transcript"))

    # Stored as manual parts under the hidden internal source; the pipeline never clusters them.
    [src] = [s for s in db.query(Source).all() if s.type == "manual"]
    assert src.active is False
    parts = db.query(RawArticle).filter_by(source_id=src.id).all()
    assert parts and all(p.status == "manual" and p.author == "TEDCO" for p in parts)
    assert {s["id"] for s in body["sources"]} == {p.id for p in parts}
    assert api.get("/api/sources").json() == []
    assert api.patch(f"/api/sources/{src.id}", json={"active": True}).status_code == 404
    assert api.delete(f"/api/sources/{src.id}").status_code == 404


def test_long_transcript_is_split_into_several_sources(api, fake_llm):
    long = ("Chair: " + "The board reviewed the capital plan line by line. " * 40 + "\n") * 25  # ~50k chars
    r = api.post("/api/transcripts/draft", json={"transcript": long})
    assert r.status_code == 201, r.text
    n = len(r.json()["sources"])
    assert n > 1 and len(fake_llm.systems("ONE PART of a transcript")) == n


def test_regenerating_a_transcript_draft_keeps_its_prompt_and_photos(api, db, fake_llm):
    up = _upload(api).json()
    draft_id = api.post("/api/transcripts/draft", json={"transcript": TRANSCRIPT, "photos": [{"upload_id": up["id"]}]}).json()["id"]
    r = api.post(f"/api/articles/{draft_id}/regenerate", json={"tone": "detailed"})
    assert r.status_code == 200, r.text
    assert len(fake_llm.systems("Potomac24, a regional news site")) == 2
    assert "900-1,000 words" in fake_llm.systems("Potomac24, a regional news site")[-1]
    assert r.json()["image_url"] == up["url"] and r.json()["image_credit"] == "Photo provided to Potomac24"
    assert db.query(GeneratedArticle).count() == 1


def test_draft_rejects_bad_input_with_readable_messages(api, fake_llm):
    r = api.post("/api/transcripts/draft", json={"transcript": "Too short."})
    assert r.status_code == 422 and "too short" in r.json()["detail"]
    r = api.post("/api/transcripts/draft", json={"transcript": "x " * 40_000})
    assert r.status_code == 422 and "limit is" in r.json()["detail"]
    r = api.post("/api/transcripts/draft", json={"transcript": TRANSCRIPT, "photos": [{"upload_id": "f" * 32}]})
    assert r.status_code == 404 and "Remove it and attach it again" in r.json()["detail"]
    assert fake_llm.calls == []


def test_docx_endpoint(api):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:p><w:r><w:t>Chair: Hello.</w:t></w:r></w:p></w:document>")
    ok = api.post("/api/transcripts/text", json={"filename": "minutes.docx", "data_base64": base64.b64encode(buf.getvalue()).decode()})
    assert ok.status_code == 200 and ok.json() == {"text": "Chair: Hello."}
    bad = api.post("/api/transcripts/text", json={"filename": "minutes.docx", "data_base64": base64.b64encode(b"nope").decode()})
    assert bad.status_code == 422 and "readable Word" in bad.json()["detail"]
    assert api.post("/api/transcripts/text", json={"filename": "a.pdf", "data_base64": ""}).status_code == 415
