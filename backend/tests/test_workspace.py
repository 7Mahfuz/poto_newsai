"""Editorial workspace: reading attached files, choosing material for the AI, chat, speakers, quotes, long
recordings sent in parts, articles and revisions."""

import base64
import io
import json
import zipfile

import pytest

from app.models import GeneratedArticle, WorkspaceItem
from app.services import documents
from app.services import workspace as svc
from app.services.llm import speech, vision
from app.services.llm.router import LLMRouter

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
TALK = (
    "[0:00:05] Host: Please welcome Jane Doe, chief executive of TEDCO.\n\n"
    "[0:00:20] Speaker 2: Thank you. Today we are announcing a forty million dollar fund for early stage companies "
    "in western Maryland. Applications open in January and close in March.\n\n"
    "[0:01:40] Speaker 3: This will bring jobs to towns that have waited a long time.\n"
)
BODY = (
    "TEDCO will open a $40 million fund for early-stage companies in western Maryland, its chief executive said, "
    'with applications accepted from January through March. "This will bring jobs," a county commissioner said.'
)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class FakeAI:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.fail = False

    def available(self):
        return True

    def complete(self, system, user, json_mode=True, **kw):
        self.calls.append((system, user))
        if self.fail:
            raise RuntimeError("provider down")
        if "editorial assistant of Potomac24" in system:
            return "Jane Doe announced a **$40 million fund** (M1, 0:00:20)."
        if "identify the speakers" in system:
            return json.dumps({"speakers": [
                {"label": "Speaker 2", "name": "Jane Doe", "role": "CEO, TEDCO", "evidence": "Introduced at 0:00:05 (M1)", "confidence": "high"},
                {"label": "Speaker 3", "name": "", "role": "", "evidence": "Not introduced", "confidence": "weird"},
            ]})
        if "pull the strongest quotes" in system:
            return json.dumps({"quotes": [
                {"text": "Today we are announcing a forty million dollar fund for early stage companies in western Maryland.",
                 "speaker": "Jane Doe", "time": "", "material": "M1", "why": "the news"},
                {"text": "This will bring um jobs to towns that waited a long time.", "speaker": "Speaker 3", "time": "", "material": "M1", "why": "impact"},
                {"text": "We will double the fund next year.", "speaker": "Jane Doe", "time": "0:09:00", "material": "M1", "why": "made up"},
            ]})
        if "news copy editor. Edit the article body" in system:
            return json.dumps({"body_md": "Shorter: " + BODY, "summary_of_changes": "Cut the intro."})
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

    def users(self, marker: str) -> list[str]:
        return [u for s, u in self.calls if marker in s]


@pytest.fixture
def ai(monkeypatch):
    from app.services import transcript, writer

    fake = FakeAI()
    router = LLMRouter({"gemini": fake}, {})
    for mod in (svc, transcript, writer):
        monkeypatch.setattr(mod, "get_router", lambda: router)
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    return fake


@pytest.fixture
def jobs_inline(sqlite_session_factory, monkeypatch):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    return draft_jobs


@pytest.fixture
def ws(api):
    r = api.post("/api/workspaces", json={"title": "TEDCO fund launch", "organization": "TEDCO", "location": "Cumberland, Md."})
    assert r.status_code == 201, r.text
    return r.json()


def add_text(api, ws_id, text=TALK, kind="transcript", title="Launch recording"):
    r = api.post(f"/api/workspaces/{ws_id}/items/text", json={"text": text, "kind": kind, "title": title})
    assert r.status_code == 201, r.text
    return r.json()


# ---- reading files ---------------------------------------------------------------------------------------


def _docx(text: str) -> bytes:
    from docx import Document

    d = Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pptx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ppt/slides/slide2.xml", "<p:sld><a:p><a:r><a:t>Panel: Funding rural founders</a:t></a:r></a:p></p:sld>")
        z.writestr("ppt/slides/slide1.xml", "<p:sld><a:p><a:r><a:t>Welcome &amp; agenda</a:t></a:r></a:p><a:p><a:r><a:t>6:00 PM doors</a:t></a:r></a:p></p:sld>")
        z.writestr("ppt/notesSlides/notesSlide1.xml", "<p:notes><a:p><a:r><a:t>Thank the sponsors</a:t></a:r></a:p></p:notes>")
    return buf.getvalue()


def _pdf(text: str) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=12)
    pdf.multi_cell(0, 8, text)
    return bytes(pdf.output())


def test_reads_word_powerpoint_excel_csv_pdf_and_subtitles():
    from openpyxl import Workbook

    assert "Jane Doe, CEO" in documents.extract("bios.docx", _docx("Jane Doe, CEO of TEDCO")).text
    deck = documents.extract("deck.pptx", _pptx())
    assert deck.text.index("Welcome & agenda") < deck.text.index("Panel: Funding")  # slide order, not file order
    assert "Speaker notes: Thank the sponsors" in deck.text and deck.meta["slides"] == 2
    wb = Workbook()
    wb.active.append(["Name", "Company"])
    wb.active.append(["Jane Doe", "TEDCO"])
    buf = io.BytesIO()
    wb.save(buf)
    assert "Jane Doe | TEDCO" in documents.extract("panel.xlsx", buf.getvalue()).text
    assert "Jane Doe | TEDCO" in documents.extract("panel.csv", b"Name,Company\nJane Doe,TEDCO\n").text
    words = "The agenda lists a keynote by Jane Doe, chief executive of TEDCO, at six in the evening. " * 3
    pdf = documents.extract("agenda.pdf", _pdf(words))
    assert "keynote by Jane Doe" in pdf.text and pdf.meta["pages"] == 1
    vtt = documents.extract("talk.vtt", b"WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<v Jane Doe>Hello everyone</v>\n")
    assert vtt.kind == "transcript" and "Hello everyone" in vtt.text


def test_scanned_pdf_and_pictures_are_read_by_the_ai(monkeypatch):
    seen = []
    monkeypatch.setattr(vision, "read", lambda data, mime, document=False: (seen.append((mime, document)) or "AGENDA 6 PM", "gemini:x"))
    scanned = documents.extract("scan.pdf", _pdf(" "))
    assert scanned.text == "AGENDA 6 PM" and seen[-1] == ("application/pdf", True)
    pic = documents.extract("Slide.PNG", PNG)
    assert pic.kind == "image" and pic.text == "AGENDA 6 PM" and seen[-1] == ("image/png", False)


def test_picture_the_ai_cannot_read_is_still_attached_with_a_warning(monkeypatch):
    def boom(*a, **k):
        raise vision.VisionError("busy")

    monkeypatch.setattr(vision, "read", boom)
    pic = documents.extract("badge.jpg", PNG)
    assert pic.text == "" and "couldn't read it" in pic.meta["warning"]


@pytest.mark.parametrize("name,msg", [("old.doc", "Save it as PDF"), ("clip.exe", "can't read .exe"), ("empty.txt", "empty")])
def test_unreadable_files_say_what_to_do(name, msg):
    with pytest.raises(documents.DocumentError, match=msg):
        documents.extract(name, b"" if name == "empty.txt" else b"data")


# ---- material for the AI ---------------------------------------------------------------------------------


def _item(n_text: str, kind="transcript", title="t") -> WorkspaceItem:
    return WorkspaceItem(kind=kind, title=title, text=n_text, enabled=True, meta={})


def test_words_whisper_makes_up_over_music_and_silence_are_dropped():
    # Real Groq segments from a speech followed by a tone: "Thank you." stretched over 30 seconds is not speech.
    segs = [
        {"start": 0.0, "end": 6.8, "text": " Commute times fall by 20 minutes. Thank you. Now I hand over to"},
        {"start": 6.8, "end": 14.1, "text": " our transit director, James Carter. Thank you Maria."},
        {"start": 30.0, "end": 60.0, "text": " Thank you."},
        {"start": 60.0, "end": 90.0, "text": " Thank you."},
        {"start": 195.0, "end": 220.0, "text": " ."},
        {"start": 221.0, "end": 223.0, "text": " Thank you."},  # a short, real thank-you stays
    ]
    out = speech.paragraphs_from_segments(segs, offset=600)
    assert out.count("Thank you") == 3
    assert out.startswith("[0:10:00] Commute times") and "[0:13:41] Thank you." in out
    assert "[0:10:30]" not in out and "[0:13:15]" not in out


def test_everything_is_sent_when_it_fits():
    text, trimmed = svc.build_materials([(1, _item("agenda text", "document", "agenda.pdf")), (2, _item(TALK))], "fund", 10_000)
    assert "[M1: agenda.pdf (document)]" in text and "forty million" in text and trimmed == []


def test_long_material_keeps_the_start_and_the_passages_about_the_question():
    filler = "\n\n".join(f"[0:{i:02d}:00] We talked about parking and the weather in paragraph {i}." for i in range(10, 60))
    filler = "\n\n".join([filler] * 3)  # about 10,000 characters each side
    long = "[0:00:01] Opening remarks by the host.\n\n" + filler + "\n\n[0:59:00] The biotech incubator will open in Frederick next spring.\n\n" + filler
    text, trimmed = svc.build_materials([(3, _item(long, title="Day one"))], "When does the biotech incubator open?", 8_000)
    assert len(text) < 8_000
    assert "Opening remarks" in text  # the start of every material
    assert "biotech incubator will open in Frederick" in text  # the passage the question is about
    assert "[...]" in text and trimmed[0]["material"] == "M3" and trimmed[0]["kept_percent"] < 100


def test_quotes_are_checked_against_the_transcript_word_for_word():
    transcripts = [(4, TALK)]
    exact = svc.verify_quote("we are announcing a forty-million dollar fund", transcripts)
    assert exact == {"check": "exact", "material": "M4", "time": "0:00:20"}
    close = svc.verify_quote("This will bring jobs to towns that waited a long time.", transcripts)
    assert close["check"] == "close" and close["time"] == "0:01:40"
    assert svc.verify_quote("We will double the fund next year.", transcripts) == {"check": "not_found"}


# ---- workspace API ---------------------------------------------------------------------------------------


def test_create_list_rename_archive_and_delete(api, ws):
    assert ws["title"] == "TEDCO fund launch" and ws["item_list"] == [] and ws["speakers"] == []
    assert [w["id"] for w in api.get("/api/workspaces").json()] == [ws["id"]]
    assert api.get("/api/workspaces", params={"q": "tedco"}).json()[0]["id"] == ws["id"]
    assert api.patch(f"/api/workspaces/{ws['id']}", json={"title": " "}).status_code == 422
    r = api.patch(f"/api/workspaces/{ws['id']}", json={"title": "Fund launch", "archived": True, "notes": "Lead with the money"})
    assert r.json()["title"] == "Fund launch" and r.json()["notes"] == "Lead with the money"
    assert api.get("/api/workspaces").json() == []
    assert len(api.get("/api/workspaces", params={"archived": True}).json()) == 1
    assert api.delete(f"/api/workspaces/{ws['id']}").status_code == 204
    assert api.get(f"/api/workspaces/{ws['id']}").status_code == 404


def test_placeholder_name_becomes_the_event_name_but_a_chosen_name_stays(api):
    blank = api.post("/api/workspaces", json={"title": ""}).json()
    assert blank["title"].startswith("New workspace, ")
    assert api.patch(f"/api/workspaces/{blank['id']}", json={"event_title": "Route 29 BRT"}).json()["title"] == "Route 29 BRT"
    api.patch(f"/api/workspaces/{blank['id']}", json={"title": "BRT story"})
    assert api.patch(f"/api/workspaces/{blank['id']}", json={"event_title": "Other"}).json()["title"] == "BRT story"


def test_attach_files_pictures_and_saved_transcripts(api, ws, monkeypatch):
    monkeypatch.setattr(vision, "read", lambda data, mime, document=False: ("PANEL: Jane Doe, TEDCO", "gemini:x"))
    doc = api.post(f"/api/workspaces/{ws['id']}/items/file", json={"filename": "bios.docx", "data_base64": b64(_docx("Jane Doe leads TEDCO"))})
    assert doc.status_code == 201 and doc.json()["kind"] == "document" and doc.json()["n"] == 1
    pic = api.post(f"/api/workspaces/{ws['id']}/items/file", json={"filename": "stage.png", "data_base64": b64(PNG)}).json()
    assert pic["kind"] == "image" and pic["upload_url"].endswith("/api/uploads/" + pic["upload_url"].rsplit("/", 1)[-1])
    assert api.get(pic["upload_url"].replace("http://testserver", "")).status_code == 200
    bad = api.post(f"/api/workspaces/{ws['id']}/items/file", json={"filename": "old.doc", "data_base64": b64(b"x")})
    assert bad.status_code == 422 and "Save it as PDF" in bad.json()["detail"]
    rec = api.post("/api/recordings", json={"title": "Interview", "body": "Q: Why Cumberland? A: The talent is here."}).json()
    item = api.post(f"/api/workspaces/{ws['id']}/items/recording", json={"recording_id": rec["id"]}).json()
    assert item["kind"] == "transcript" and item["recording_id"] == rec["id"] and item["n"] == 3
    full = api.get(f"/api/workspaces/{ws['id']}/items/{item['id']}").json()
    assert full["text"].startswith("Q: Why Cumberland")
    off = api.patch(f"/api/workspaces/{ws['id']}/items/{doc.json()['id']}", json={"enabled": False}).json()
    assert off["enabled"] is False
    assert api.delete(f"/api/workspaces/{ws['id']}/items/{pic['id']}").status_code == 204
    assert [i["n"] for i in api.get(f"/api/workspaces/{ws['id']}").json()["item_list"]] == [1, 2]


def test_chat_reads_the_material_and_saves_both_turns(api, ws, ai):
    add_text(api, ws["id"])
    add_text(api, ws["id"], "Secret agenda", kind="document", title="Old agenda")
    old = api.get(f"/api/workspaces/{ws['id']}").json()["item_list"][1]
    api.patch(f"/api/workspaces/{ws['id']}/items/{old['id']}", json={"enabled": False})
    r = api.post(f"/api/workspaces/{ws['id']}/chat", json={"message": "What was announced?"})
    assert r.status_code == 200, r.text
    asked, reply = r.json()
    assert asked["role"] == "user" and reply["role"] == "assistant" and "$40 million" in reply["content"]
    prompt = ai.users("editorial assistant")[-1]
    assert "[M1: Launch recording (transcript)]" in prompt and "forty million" in prompt
    assert "Secret agenda" not in prompt  # switched off
    assert "HOUSE STYLE" in prompt and "Host: TEDCO" in prompt and prompt.rstrip().endswith("What was announced?")
    api.post(f"/api/workspaces/{ws['id']}/chat", json={"message": "And when?"})
    assert "EDITOR: What was announced?" in ai.users("editorial assistant")[-1]  # the conversation so far goes along
    assert len(api.get(f"/api/workspaces/{ws['id']}").json()["message_list"]) == 4


def test_failed_answer_saves_nothing_so_the_editor_can_resend(api, ws, ai):
    ai.fail = True
    r = api.post(f"/api/workspaces/{ws['id']}/chat", json={"message": "Hello?"})
    assert r.status_code == 503 and "couldn't answer" in r.json()["detail"]
    assert api.get(f"/api/workspaces/{ws['id']}").json()["message_list"] == []


def test_speakers_are_suggested_confirmed_and_put_into_the_transcript(api, ws, ai):
    add_text(api, ws["id"])
    found = api.post(f"/api/workspaces/{ws['id']}/speakers/suggest").json()["speakers"]
    assert found[0]["name"] == "Jane Doe" and found[1]["confidence"] == "low"
    saved = api.put(f"/api/workspaces/{ws['id']}/speakers", json={"speakers": [
        {"label": "Speaker 2", "name": "Jane Doe", "role": "CEO, TEDCO"},
        {"label": "Speaker 3", "name": "John Roe", "role": "Allegany County commissioner"},
        {"label": "Speaker 3", "name": "John Roe", "role": "dup"},
    ]}).json()
    assert len(saved) == 2
    assert api.post(f"/api/workspaces/{ws['id']}/speakers/apply").json() == {"changed": 2}
    item = api.get(f"/api/workspaces/{ws['id']}").json()["item_list"][0]
    text = api.get(f"/api/workspaces/{ws['id']}/items/{item['id']}").json()["text"]
    assert "[0:00:20] Jane Doe: Thank you." in text and "[0:01:40] John Roe: This will" in text and "Speaker 2" not in text
    api.post(f"/api/workspaces/{ws['id']}/chat", json={"message": "Who spoke?"})
    assert "Speaker 2 = Jane Doe, CEO, TEDCO" in ai.users("editorial assistant")[-1]


def test_quotes_come_back_checked(api, ws, ai):
    assert api.post(f"/api/workspaces/{ws['id']}/quotes", json={}).status_code == 422  # no transcript yet
    add_text(api, ws["id"])
    msg = api.post(f"/api/workspaces/{ws['id']}/quotes", json={"focus": "funding"}).json()
    checks = [q["check"] for q in msg["meta"]["quotes"]]
    assert checks == ["exact", "close", "not_found"]
    assert msg["meta"]["quotes"][0]["time"] == "0:00:20"
    assert "1 not found" in msg["content"]
    assert "FOCUS: funding" in ai.users("pull the strongest quotes")[-1]


def test_long_recording_arrives_in_parts_in_order_and_can_resume(api, ws, monkeypatch):
    calls = []

    def fake_transcribe(audio, filename, mime, vocabulary=None, language=None, **kw):
        calls.append(kw)
        return f"[{speech.clock(kw['offset_seconds'])}] part says {audio.decode()}", "groq:whisper"

    monkeypatch.setattr(speech, "transcribe", fake_transcribe)
    start = {"filename": "day1.mp4", "size": 900_000_000, "parts_total": 2, "duration_seconds": 1200}
    item = api.post(f"/api/workspaces/{ws['id']}/items/media", json=start).json()
    assert item["status"] == "transcribing" and item["meta"]["parts_done"] == 0
    url = f"/api/workspaces/{ws['id']}/items/{item['id']}/parts"
    part = {"mime_type": "audio/ogg", "offset_seconds": 0}
    assert api.post(url, json={**part, "n": 2, "data_base64": b64(b"two")}).status_code == 409  # out of order
    one = api.post(url, json={**part, "n": 1, "data_base64": b64(b"one")}).json()
    assert one["meta"]["parts_done"] == 1 and one["status"] == "transcribing"
    # The tab was closed: the same file again resumes the same item.
    again = api.post(f"/api/workspaces/{ws['id']}/items/media", json=start).json()
    assert again["id"] == item["id"] and again["meta"]["parts_done"] == 1
    done = api.post(url, json={**part, "n": 2, "offset_seconds": 600, "data_base64": b64(b"two")}).json()
    assert done["status"] == "ready" and done["meta"]["transcribed_with"] == ["groq:whisper"]
    text = api.get(f"/api/workspaces/{ws['id']}/items/{item['id']}").json()["text"]
    assert text == "[0:00:00] part says one\n\n[0:10:00] part says two"
    assert calls[-1]["timed"] is True and calls[-1]["offset_seconds"] == 600


def test_rate_limit_keeps_what_was_done_and_stopping_early_keeps_the_text(api, ws, monkeypatch):
    def limited(*a, **k):
        raise speech.SpeechError("The recording couldn't be transcribed: groq: rate limited (x) | gemini: rate limited (y)")

    item = api.post(f"/api/workspaces/{ws['id']}/items/media", json={"filename": "a.mp3", "size": 5, "parts_total": 3}).json()
    url = f"/api/workspaces/{ws['id']}/items/{item['id']}"
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: ("[0:00:00] hello", "groq:whisper"))
    api.post(url + "/parts", json={"n": 1, "data_base64": b64(b"x"), "mime_type": "audio/mpeg"})
    monkeypatch.setattr(speech, "transcribe", limited)
    r = api.post(url + "/parts", json={"n": 2, "data_base64": b64(b"x"), "mime_type": "audio/mpeg"})
    assert r.status_code == 429 and "Everything so far is saved" in r.json()["detail"]
    fin = api.post(url + "/finish", json={"stopped": True}).json()
    assert fin["status"] == "ready" and "Stopped after part 1 of 3" in fin["meta"]["warning"]


def test_speaker_mode_tells_the_ai_who_spoke_before(api, ws, monkeypatch):
    seen = []
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: (seen.append(k) or "[0:05:00] Jane Doe: More news.", "gemini:x"))
    api.put(f"/api/workspaces/{ws['id']}/speakers", json={"speakers": [{"label": "Speaker 1", "name": "Jane Doe", "role": ""}]})
    item = api.post(f"/api/workspaces/{ws['id']}/items/media", json={"filename": "b.m4a", "size": 9, "parts_total": 2, "speakers": True}).json()
    url = f"/api/workspaces/{ws['id']}/items/{item['id']}/parts"
    api.post(url, json={"n": 1, "data_base64": b64(b"x"), "mime_type": "audio/mp4"})
    api.post(url, json={"n": 2, "data_base64": b64(b"x"), "mime_type": "audio/mp4", "offset_seconds": 300})
    assert seen[1]["speakers"] is True
    assert "Speaker 1 = Jane Doe" in seen[1]["speaker_context"] and "More news." in seen[1]["speaker_context"]
    assert not api.get(f"/api/workspaces/{ws['id']}/items/{item['id']}").json()["meta"].get("warning")


def test_speaker_mode_says_when_labels_were_skipped(api, ws, monkeypatch):
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: ("[0:00:00] Words without labels.", "groq:whisper"))
    item = api.post(f"/api/workspaces/{ws['id']}/items/media", json={"filename": "c.m4a", "size": 9, "parts_total": 1, "speakers": True}).json()
    out = api.post(f"/api/workspaces/{ws['id']}/items/{item['id']}/parts", json={"n": 1, "data_base64": b64(b"x"), "mime_type": "audio/mp4"}).json()
    assert out["status"] == "ready" and "No speaker labels in this recording" in out["meta"]["warning"]


def test_article_is_written_from_the_workspace_and_revised_with_undo(api, db, ws, ai, jobs_inline):
    add_text(api, ws["id"])
    add_text(api, ws["id"], "Agenda: 6 PM welcome by Jane Doe. 6:30 PM fund announcement.", kind="document", title="agenda.pdf")
    api.put(f"/api/workspaces/{ws['id']}/speakers", json={"speakers": [{"label": "Speaker 2", "name": "Jane Doe", "role": "CEO, TEDCO"}]})
    job = api.post(f"/api/workspaces/{ws['id']}/articles", json={"note": "Lead with the money", "tone": "neutral"})
    assert job.status_code == 202, job.text
    full = api.get(f"/api/workspaces/{ws['id']}").json()
    draft = full["drafts"][0]
    assert draft["status"] == "done" and draft["headline"].startswith("TEDCO opens") and draft["article_status"] == "draft"
    assert full["message_list"][-1]["kind"] == "article" and full["message_list"][-1]["article_id"] == draft["article_id"]
    fact_prompts = ai.users("ONE PART of a transcript")
    assert len(fact_prompts) == 2 and "Event material (not spoken): agenda.pdf" not in fact_prompts[0]
    writer_prompt = ai.users("Potomac24, a regional news site")[-1]
    assert "HOUSE STYLE" in writer_prompt and "Lead with the money" in writer_prompt
    assert "Jane Doe, CEO, TEDCO, spoke at the event." in writer_prompt  # confirmed speakers become facts

    url = f"/api/workspaces/{ws['id']}/drafts/{draft['article_id']}/revise"
    rev = api.post(url, json={"instruction": "Shorter intro"}).json()
    assert rev["kind"] == "revision" and rev["meta"]["before"] == BODY and rev["content"] == "Cut the intro."
    assert db.get(GeneratedArticle, draft["article_id"]).body_md.startswith("Shorter:")
    assert api.post(f"/api/workspaces/{ws['id']}/messages/{rev['id']}/restore").status_code == 200
    db.expire_all()
    assert db.get(GeneratedArticle, draft["article_id"]).body_md == BODY
    db.get(GeneratedArticle, draft["article_id"]).status = "approved"
    db.commit()
    blocked = api.post(url, json={"instruction": "Longer"})
    assert blocked.status_code == 409 and "Move it back to review" in blocked.json()["detail"]


def test_article_needs_material_and_refuses_too_much(api, ws, monkeypatch):
    r = api.post(f"/api/workspaces/{ws['id']}/articles", json={})
    assert r.status_code == 422 and "nothing to write from" in r.json()["detail"]
    monkeypatch.setattr(svc, "MAX_ARTICLE_PARTS", 1)
    add_text(api, ws["id"], TALK * 60)
    r = api.post(f"/api/workspaces/{ws['id']}/articles", json={})
    assert r.status_code == 422 and "Switch off" in r.json()["detail"]


def test_a_progress_note_that_cannot_be_saved_does_not_stop_the_article(api, ws, ai, jobs_inline, monkeypatch, sqlite_session_factory):
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] > 1:  # the job's own session works; the progress-note sessions after it fail (a locked database)
            raise RuntimeError("database is locked")
        return sqlite_session_factory()

    monkeypatch.setattr(jobs_inline, "session_factory", flaky)
    add_text(api, ws["id"])
    api.post(f"/api/workspaces/{ws['id']}/articles", json={"note": None, "tone": "neutral"})
    assert calls["n"] > 1
    assert api.get(f"/api/workspaces/{ws['id']}").json()["drafts"][0]["status"] == "done"
