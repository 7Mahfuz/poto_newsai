"""Recordings inbox: device keys, the ingest API, background transcription (resuming after a limit), the
Google Drive folder, email attachments and moving a transcript into a workspace."""

import base64
import os
import subprocess
from email.message import EmailMessage

import httpx
import pytest

from app.models import InboxRecording
from app.services import inbox as svc
from app.services.llm import speech


@pytest.fixture
def inline(sqlite_session_factory, monkeypatch):
    """Transcribe in the request instead of a background thread."""
    monkeypatch.setattr(svc, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(svc, "start", svc.process)
    return svc


@pytest.fixture
def key(api):
    r = api.post("/api/inbox/tokens", json={"name": "Reporter phone"})
    assert r.status_code == 201
    return r.json()


def send(api, key, **body):
    return api.post("/api/ingest/recordings", json=body, headers={"Authorization": f"Bearer {key['token']}"})


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_keys_are_shown_once_and_can_be_revoked(api, key):
    assert key["token"].startswith("nai_") and key["prefix"] == key["token"][:10]
    listed = api.get("/api/inbox/tokens").json()
    assert listed[0]["name"] == "Reporter phone" and "token" not in listed[0]
    assert api.post("/api/ingest/recordings", json={"transcript_text": "hi"}).status_code == 401
    assert send(api, {"token": "nai_wrong"}, transcript_text="hi").status_code == 401
    assert send(api, key, transcript_text="Hello from the field.").status_code == 202
    assert api.get("/api/inbox/tokens").json()[0]["last_used_at"] is not None
    api.delete(f"/api/inbox/tokens/{key['id']}")
    assert send(api, key, transcript_text="hi").status_code == 401


def test_a_transcript_from_the_recorders_app_is_ready_at_once(api, key):
    api.put("/api/recordings/corrections", json={"items": [{"wrong": "Ted Co", "right": "TEDCO"}]})
    r = send(api, key, title="Plaud: TEDCO interview", transcript_text="Ted Co opened a new fund.", external_id="plaud-77")
    assert r.json()["status"] == "done"
    again = send(api, key, title="again", transcript_text="Ted Co opened a new fund.", external_id="plaud-77")
    assert again.json() == {"id": r.json()["id"], "status": "done", "duplicate": True}
    item = api.get(f"/api/inbox/{r.json()['id']}").json()
    assert item["text"] == "TEDCO opened a new fund." and item["sender"] == "Reporter phone"


def test_audio_is_transcribed_in_the_background(api, key, inline, monkeypatch):
    monkeypatch.setattr(speech, "transcribe", lambda audio, name, mime, vocab=None, language=None, **k: ("[0:00:00] Hello.", "groq:whisper"))
    r = send(api, key, filename="interview.m4a", mime_type="audio/mp4", data_base64=b64(b"fake m4a"))
    rec = api.get(f"/api/inbox/{r.json()['id']}").json()
    assert rec["status"] == "done" and rec["text"] == "[0:00:00] Hello." and rec["transcribed_with"] == "groq:whisper"
    assert rec["parts_done"] == 1


def test_wrong_files_and_empty_requests_are_refused_readably(api, key):
    assert send(api, key, filename="notes.pdf", data_base64=b64(b"%PDF")).status_code == 415
    assert send(api, key, title="nothing").status_code == 422
    assert send(api, key, audio_url="file:///etc/passwd").status_code == 422


def test_long_recording_resumes_after_the_free_limit(api, key, inline, db, monkeypatch, tmp_path):
    def fake_split(src, out_dir, part_seconds=600):
        paths = []
        for i in range(3):
            p = os.path.join(out_dir, f"part{i:04d}.ogg")
            open(p, "wb").write(f"part{i}".encode())
            paths.append(p)
        return paths, 1700

    monkeypatch.setattr(svc, "split_audio", fake_split)
    calls = []

    def first_two(audio, name, mime, vocab=None, language=None, **k):
        calls.append(k["offset_seconds"])
        if len(calls) == 3:
            raise speech.SpeechError("The recording couldn't be transcribed: groq: rate limited (daily) | gemini: rate limited")
        return f"[{speech.clock(k['offset_seconds'])}] {audio.decode()}", "groq:whisper"

    monkeypatch.setattr(speech, "transcribe", first_two)
    big = b"x" * (speech.MAX_AUDIO_BYTES + 10)  # too big to send whole: cut on the server
    r = send(api, key, filename="day.mp3", data_base64=b64(big))
    rec = api.get(f"/api/inbox/{r.json()['id']}").json()
    assert rec["status"] == "failed" and "carries on from part 3" in rec["error"]
    assert rec["parts_done"] == 2 and rec["duration_seconds"] == 1700

    monkeypatch.setattr(speech, "transcribe", lambda audio, *a, **k: (f"[{speech.clock(k['offset_seconds'])}] {audio.decode()}", "groq:whisper"))
    api.post(f"/api/inbox/{rec['id']}/retry")
    done = api.get(f"/api/inbox/{rec['id']}").json()
    assert done["status"] == "done"
    assert done["text"] == "[0:00:00] part0\n\n[0:10:00] part1\n\n[0:20:00] part2"
    db.expire_all()
    assert db.get(InboxRecording, rec["id"]).data is None  # the audio isn't kept once transcribed


@pytest.mark.skipif(svc.ffmpeg_exe() is None, reason="ffmpeg not available")
def test_ffmpeg_cuts_a_long_video_into_small_speech_parts(tmp_path):
    src = tmp_path / "talk.mp4"
    subprocess.run([
        svc.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1260",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1260:r=1", "-shortest", "-c:a", "aac", "-c:v", "libx264", str(src),
    ], check=True, timeout=300)
    out = tmp_path / "parts"
    out.mkdir()
    parts, duration = svc.split_audio(str(src), str(out))
    assert len(parts) == 3 and duration == 1260
    assert all(os.path.getsize(p) < speech.MAX_AUDIO_BYTES / 4 for p in parts)  # 2-3 MB per 10 minutes, far under the limit


def test_move_into_a_new_or_existing_workspace(api, key):
    rid = send(api, key, title="Pitch night", transcript_text="Winners were announced.").json()["id"]
    moved = api.post(f"/api/inbox/{rid}/move", json={"new_workspace_title": "Pitch night 2026"}).json()
    ws = api.get(f"/api/workspaces/{moved['workspace_id']}").json()
    assert ws["title"] == "Pitch night 2026" and ws["item_list"][0]["kind"] == "transcript"
    assert api.get("/api/inbox").json()["items"] == []  # filed: hidden from the inbox
    assert len(api.get("/api/inbox", params={"show_filed": True}).json()["items"]) == 1
    rid2 = send(api, key, title="Follow-up", transcript_text="More details.").json()["id"]
    assert api.post(f"/api/inbox/{rid2}/move", json={"workspace_id": ws["id"]}).status_code == 200
    assert len(api.get(f"/api/workspaces/{ws['id']}").json()["item_list"]) == 2


def test_unfinished_recordings_cannot_be_moved(api, key, monkeypatch):
    monkeypatch.setattr(svc, "start", lambda rec_id: None)  # stays queued
    rid = send(api, key, filename="a.mp3", data_base64=b64(b"x")).json()["id"]
    r = api.post(f"/api/inbox/{rid}/move", json={"new_workspace_title": "x"})
    assert r.status_code == 409 and "finished transcript" in r.json()["detail"]
    assert api.get("/api/workspaces").json() == []  # the new workspace wasn't left behind


def test_drive_folder_adds_new_audio_once(db, monkeypatch):
    monkeypatch.setattr(svc, "_drive_token", lambda: "tok")
    monkeypatch.setattr(svc, "start", lambda rec_id: None)
    monkeypatch.setattr(svc, "get_settings", lambda: type("S", (), {"drive_inbox_folder_id": "folder1"})())
    files = {"files": [
        {"id": "f1", "name": "Voice 001.m4a", "mimeType": "audio/mp4", "size": "123", "createdTime": "2026-12-07T10:00:00Z"},
        {"id": "f2", "name": "agenda.pdf", "mimeType": "application/pdf", "size": "5"},
        {"id": "f3", "name": "Panel.mov", "mimeType": "video/quicktime", "size": "999"},
    ]}

    def handler(request: httpx.Request):
        assert request.headers["authorization"] == "Bearer tok" and "'folder1' in parents" in request.url.params["q"]
        return httpx.Response(200, json=files)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert svc.check_drive(db, http) == 2
    assert svc.check_drive(db, http) == 0  # already imported
    rows = db.query(InboxRecording).order_by(InboxRecording.id).all()
    assert [r.source_ref for r in rows] == ["f1", "f3"] and rows[0].recorded_at is not None


def test_email_attachments_that_are_recordings():
    msg = EmailMessage()
    msg["Subject"] = "Interview with the mayor"
    msg.set_content("See attached")
    msg.add_attachment(b"audio", maintype="audio", subtype="mp4", filename="mayor.m4a")
    msg.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="notes.pdf")
    assert svc.recordings_from_message(msg) == [("mayor.m4a", "audio/mp4", b"audio")]


def test_scheduled_check_needs_the_trigger_token(api, monkeypatch):
    from app.api import inbox as inbox_api

    monkeypatch.setattr(inbox_api, "get_settings", lambda: type("S", (), {"pipeline_trigger_token": "secret-token"})())
    assert api.post("/api/ingest/check").status_code == 401
    assert api.post("/api/ingest/check", headers={"Authorization": "Bearer nope"}).status_code == 401
    r = api.post("/api/ingest/check", headers={"Authorization": "Bearer secret-token"})
    assert r.status_code == 200 and r.json()["checked"] is True


def test_the_api_checks_drive_and_email_itself_only_when_one_is_set_up(monkeypatch):
    started = []
    monkeypatch.setattr(svc.threading, "Thread", lambda **kw: started.append(kw) or type("T", (), {"start": lambda self: None})())
    monkeypatch.setattr(svc, "drive_enabled", lambda: False)
    monkeypatch.setattr(svc, "email_enabled", lambda: False)
    assert svc.start_auto_check() is False and started == []
    monkeypatch.setattr(svc, "drive_enabled", lambda: True)
    assert svc.start_auto_check() is True and started[0]["daemon"] is True
