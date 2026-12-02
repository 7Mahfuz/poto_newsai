"""Record & transcribe: master corrections, speech to text, AI polish / edits and saved transcripts."""

import base64
import json

import pytest

from app.services import recordings as svc
from app.services.llm import speech
from app.services.llm.router import LLMRouter

SPEECH = "um so Ted Co is opening a new fund in Potomac 24 country, uh, applications open in January.\n"


class FakeLLM:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self, reply=None):
        self.calls: list[tuple[str, str]] = []
        self.reply = reply

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if self.reply is not None:
            return self.reply(user)
        part = user.split("TRANSCRIPT PART:\n", 1)[-1].split("TRANSCRIPT:\n", 1)[-1]
        # Polish returns the part cleaned but with the misheard name kept, so the master list must fix it.
        return json.dumps({"text": part.replace("um ", "").replace("uh, ", ""), "summary_of_changes": "Removed filler."})


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    return fake


@pytest.fixture
def corrections(api):
    r = api.put("/api/recordings/corrections", json={"items": [
        {"wrong": "Ted Co", "right": "TEDCO"},
        {"wrong": "Potomac 24", "right": "Potomac24"},
    ]})
    assert r.status_code == 200
    return r.json()


# ---- master corrections ---------------------------------------------------------------------------------


def test_apply_corrections_whole_words_case_insensitive():
    items = [{"wrong": "ted", "right": "TED"}, {"wrong": "Potomac 24", "right": "Potomac24"}]
    text, applied = svc.apply_corrections("Ted spoke. Tedious, but potomac 24 and Potomac24 stay.", items)
    assert text == "TED spoke. Tedious, but Potomac24 and Potomac24 stay."
    assert {c["wrong"]: c["count"] for c in applied} == {"ted": 1, "Potomac 24": 1}


def test_already_correct_words_are_not_counted():
    text, applied = svc.apply_corrections("TEDCO said", [{"wrong": "tedco", "right": "TEDCO"}])
    assert text == "TEDCO said" and applied == []


def test_corrections_are_cleaned_and_deduplicated(api):
    r = api.put("/api/recordings/corrections", json={"items": [
        {"wrong": "  Ted   Co ", "right": "TEDCO"},
        {"wrong": "ted co", "right": "Something else"},  # same heard phrase: first row wins
        {"wrong": "", "right": "x"},
        {"wrong": "same", "right": "same"},
    ]})
    assert r.json() == [{"wrong": "Ted Co", "right": "TEDCO"}]
    assert api.get("/api/recordings/corrections").json() == [{"wrong": "Ted Co", "right": "TEDCO"}]


def test_apply_endpoint_reports_what_changed(api, corrections):
    r = api.post("/api/recordings/corrections/apply", json={"text": SPEECH})
    body = r.json()
    assert "TEDCO" in body["text"] and "Potomac24" in body["text"]
    assert body["summary_of_changes"] == "Fixed 2 words."


# ---- speech to text --------------------------------------------------------------------------------------


def test_transcribe_sends_vocabulary_and_applies_corrections(api, corrections, monkeypatch):
    seen = {}

    def fake_transcribe(audio, filename, mime, vocab, language):
        seen.update(audio=audio, mime=mime, vocab=vocab, language=language)
        return SPEECH, "groq:whisper-large-v3-turbo"

    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    r = api.post("/api/recordings/transcribe", json={
        "filename": "part-1.webm", "mime_type": "audio/webm;codecs=opus",
        "data_base64": "data:audio/webm;base64," + base64.b64encode(b"OggS-audio").decode(), "language": "en",
    })
    assert r.status_code == 200, r.text
    assert seen == {"audio": b"OggS-audio", "mime": "audio/webm", "vocab": ["TEDCO", "Potomac24"], "language": "en"}
    assert "TEDCO is opening" in r.json()["text"]
    assert len(r.json()["corrections"]) == 2


def test_transcribe_rejects_non_audio_and_bad_base64(api):
    r = api.post("/api/recordings/transcribe", json={"filename": "notes.pdf", "mime_type": "application/pdf", "data_base64": "AAAA"})
    assert r.status_code == 422 and "doesn't look like audio" in r.json()["detail"]
    r = api.post("/api/recordings/transcribe", json={"filename": "a.webm", "data_base64": "not base64!"})
    assert r.status_code == 422


def test_transcribe_without_any_provider_explains_setup(api, monkeypatch):
    class Off:
        def available(self):
            return False

    monkeypatch.setattr(speech, "get_router", lambda: LLMRouter({"groq": Off(), "gemini": Off()}, {}))
    r = api.post("/api/recordings/transcribe", json={"filename": "a.webm", "data_base64": base64.b64encode(b"x").decode()})
    assert r.status_code == 503 and "GROQ_API_KEYS" in r.json()["detail"]


def test_audio_type_falls_back_to_extension():
    assert speech.audio_type("memo.m4a", "") == "audio/mp4"
    assert speech.audio_type("x.webm", "video/webm") == "audio/webm"
    with pytest.raises(speech.BadAudio):
        speech.audio_type("x.docx", "application/octet-stream")


# ---- AI polish and edits ---------------------------------------------------------------------------------


def test_polish_keeps_content_and_house_spellings(api, corrections, fake_llm):
    r = api.post("/api/recordings/polish", json={"text": SPEECH * 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "um " not in body["text"] and "TEDCO" in body["text"] and "Potomac24" in body["text"]
    assert 'CORRECTIONS (heard -> correct spelling):\n- "Ted Co" -> "TEDCO"' in fake_llm.calls[0][1]


def test_polish_keeps_a_part_the_ai_cut_short(api, monkeypatch):
    fake = FakeLLM(reply=lambda user: json.dumps({"text": "Short.", "summary_of_changes": "x"}))
    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    r = api.post("/api/recordings/polish", json={"text": SPEECH * 3})
    assert r.json()["text"] == (SPEECH * 3).strip()
    assert "kept as they were" in r.json()["summary_of_changes"]


def test_long_transcripts_are_polished_in_parts(api, fake_llm):
    text = ("A sentence about the county budget and the new school. " * 40 + "\n\n") * 12  # ~27k chars
    r = api.post("/api/recordings/polish", json={"text": text})
    assert r.status_code == 200
    assert len(fake_llm.calls) >= 3
    assert "PART 1 of" in fake_llm.calls[0][1]


def test_revise_follows_the_instruction(api, corrections, monkeypatch):
    fake = FakeLLM(reply=lambda user: json.dumps({"text": "Q: Who? A: Ted Co.", "summary_of_changes": "Converted to Q&A."}))
    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    r = api.post("/api/recordings/revise", json={"text": SPEECH, "instruction": "Convert to Q&A"})
    assert r.json()["text"] == "Q: Who? A: TEDCO."
    assert r.json()["summary_of_changes"] == "Converted to Q&A."
    assert fake.calls[0][1].startswith("INSTRUCTION: Convert to Q&A")


def test_edits_reject_empty_and_oversized_text(api, fake_llm):
    assert api.post("/api/recordings/polish", json={"text": "   "}).status_code == 422
    r = api.post("/api/recordings/polish", json={"text": "x" * (svc.MAX_TEXT_CHARS + 1)})
    assert r.status_code == 422 and "split it" in r.json()["detail"]
    assert fake_llm.calls == []


def test_ai_failure_is_a_readable_503(api, monkeypatch):
    class Down(FakeLLM):
        def complete(self, system, user, **kw):
            raise RuntimeError("upstream exploded")

    monkeypatch.setattr(svc, "get_router", lambda: LLMRouter({"gemini": Down()}, {}))
    r = api.post("/api/recordings/revise", json={"text": SPEECH, "instruction": "fix"})
    assert r.status_code == 503 and r.json()["detail"].startswith("The AI couldn't make that change")


# ---- saved transcripts -----------------------------------------------------------------------------------


def test_save_list_update_delete(api):
    r = api.post("/api/recordings", json={"title": "", "body": SPEECH, "origin": "recording", "duration_seconds": 95})
    assert r.status_code == 201
    rec = r.json()
    assert rec["title"].startswith("um so Ted Co") and rec["words"] == len(SPEECH.split())
    assert rec["updated_at"].endswith(("Z", "+00:00"))  # an offset, or the browser reads it as local time

    listed = api.get("/api/recordings").json()
    assert [x["id"] for x in listed] == [rec["id"]] and "body" not in listed[0]

    r = api.patch(f"/api/recordings/{rec['id']}", json={"title": "Board meeting", "body": "New text"})
    assert r.json()["title"] == "Board meeting" and r.json()["body"] == "New text"

    assert api.delete(f"/api/recordings/{rec['id']}").status_code == 204
    assert api.get(f"/api/recordings/{rec['id']}").status_code == 404


def test_cannot_save_an_empty_transcript(api):
    assert api.post("/api/recordings", json={"body": "  "}).status_code == 422
    rec = api.post("/api/recordings", json={"body": "text"}).json()
    assert api.patch(f"/api/recordings/{rec['id']}", json={"body": ""}).status_code == 422
