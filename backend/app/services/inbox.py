"""Recordings inbox: recordings that arrive by themselves and are transcribed before anyone opens them.

Ways in:
  * the ingest API (POST /api/ingest/recordings) with a per-device key: a phone app, a recorder's app or an
    automation sends the audio, a link to it, or its own transcript;
  * a Google Drive folder the team (or Zapier's free plan, from Plaud / Otter) saves recordings into;
  * an email folder recordings are forwarded to.

Each recording is transcribed in the background, one at a time (the free speech-to-text plans are rate
limited). Long recordings are cut on the server with ffmpeg into 10-minute parts; progress is saved per part,
so a limit or a restart carries on where it stopped. Then an editor moves the transcript into a workspace.
"""

from __future__ import annotations

import email
import hashlib
import imaplib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.policy import default as default_policy
from email.utils import parseaddr

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import IngestToken, InboxRecording, Workspace, WorkspaceItem, utcnow
from app.services import recordings as rec_svc
from app.services.llm import speech

log = logging.getLogger(__name__)

PART_SECONDS = 600
MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024  # 1 GB: about 8 hours of phone-quality audio, or a long video
MAX_EMAIL_ATTACHMENT = 25 * 1024 * 1024
EMAIL_LOOKBACK_DAYS = 7
CHECK_EVERY_SECONDS = 120  # opening the inbox checks Drive and email at most this often
AUTO_CHECK_SECONDS = 3600  # and the API itself checks once an hour while it is running
MEDIA_EXTS = {
    "mp3", "m4a", "mp4", "wav", "webm", "ogg", "oga", "opus", "aac", "flac", "mpeg", "mpga", "mov", "m4v", "mkv", "3gp", "amr", "wma",
}
RATE_HINT = (
    "The free transcription limit is used up for now (about 8 hours of audio a day). What was done is kept: "
    "press Try again later and it carries on from part {next}."
)

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inbox")
session_factory = SessionLocal  # tests point this at their own database
_last_check = {"at": 0.0}
_check_lock = threading.Lock()


class InboxError(ValueError):
    """Message for the editor (or the sending app)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- Device keys -----------------------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(db: Session, name: str) -> tuple[IngestToken, str]:
    plain = "nai_" + secrets.token_urlsafe(30)
    row = IngestToken(name=name.strip()[:120] or "Recorder", token_hash=_hash(plain), prefix=plain[:10], active=True)
    db.add(row)
    db.commit()
    return row, plain


def check_token(db: Session, authorization: str | None) -> IngestToken | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    row = db.scalar(select(IngestToken).where(IngestToken.token_hash == _hash(authorization[7:].strip())))
    if row is None or not row.active:
        return None
    row.last_used_at = utcnow()
    db.commit()
    return row


# ---- Receiving -------------------------------------------------------------------------------------------


def is_media(filename: str | None, mime: str | None) -> bool:
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    return ext in MEDIA_EXTS or (mime or "").startswith(("audio/", "video/"))


def receive(
    db: Session,
    *,
    source: str,
    title: str,
    filename: str | None = None,
    mime_type: str | None = None,
    data: bytes | None = None,
    audio_url: str | None = None,
    text: str | None = None,
    source_ref: str | None = None,
    sender: str | None = None,
    size: int | None = None,
    recorded_at: datetime | None = None,
) -> tuple[InboxRecording, bool]:
    """(recording, created). A recording already received (same source and reference) isn't added twice."""
    if source_ref:
        existing = db.scalar(select(InboxRecording).where(InboxRecording.source == source, InboxRecording.source_ref == source_ref))
        if existing is not None:
            return existing, False
    if not (data or audio_url or (text or "").strip() or source == "drive"):
        raise InboxError("Send the audio (data_base64 or audio_url) or a transcript (transcript_text).")
    rec = InboxRecording(
        title=(title or filename or "Recording").strip()[:300], source=source, source_ref=source_ref, sender=sender,
        filename=filename, mime_type=mime_type, size=size if size is not None else (len(data) if data else None),
        data=data, audio_url=audio_url, text="", recorded_at=recorded_at, parts_done=0,
    )
    if (text or "").strip() and not (data or audio_url):
        # The recorder's app transcribed it already: use its text.
        corrected, _ = rec_svc.apply_corrections(text.strip(), rec_svc.load_corrections(db))
        rec.text, rec.status, rec.finished_at, rec.transcribed_with = corrected, "done", _now(), "sent with the recording"
    else:
        rec.status = "queued"
    db.add(rec)
    db.commit()
    if rec.status == "queued":
        start(rec.id)
    return rec, True


def start(rec_id: int) -> None:
    _pool.submit(process, rec_id)


def recover(db: Session) -> int:
    """At startup: carry on with recordings that were waiting or half done when the server stopped."""
    rows = list(db.scalars(select(InboxRecording.id).where(InboxRecording.status.in_(["queued", "transcribing"]))))
    for rec_id in rows:
        db.get(InboxRecording, rec_id).status = "queued"
    db.commit()
    for rec_id in rows:
        start(rec_id)
    return len(rows)


# ---- Transcribing ----------------------------------------------------------------------------------------


def ffmpeg_exe() -> str | None:
    configured = get_settings().ffmpeg_path.strip()
    if configured:
        return configured if os.path.exists(configured) else None
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:  # local development: the imageio-ffmpeg wheel ships a binary
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - not installed or no binary for this platform
        return None


def split_audio(src: str, out_dir: str, part_seconds: int = PART_SECONDS) -> tuple[list[str], int | None]:
    """Cut any audio or video into small speech-quality parts (mono 16 kHz Opus, ~1.8 MB per 10 minutes).
    Returns (part paths in order, duration in seconds)."""
    exe = ffmpeg_exe()
    if exe is None:
        raise InboxError(
            "This recording is too long or not a plain audio file, and the server can't cut it (ffmpeg isn't installed). "
            "Open a workspace and add it there: the browser cuts it into parts."
        )
    cmd = [
        exe, "-hide_banner", "-nostdin", "-y", "-i", src, "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
        "-c:a", "libopus", "-b:a", "24k", "-f", "segment", "-segment_time", str(part_seconds), "-reset_timestamps", "1",
        os.path.join(out_dir, "part%04d.ogg"),
    ]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=4 * 3600)
    m = re.search(r"Duration: (\d+):(\d{2}):(\d{2})", run.stderr or "")
    duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None
    parts = sorted(os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.startswith("part") and f.endswith(".ogg"))
    if run.returncode != 0 or not parts:
        tail = (run.stderr or "").strip().splitlines()[-1:] or ["no audio found"]
        raise InboxError(f"The recording couldn't be read as audio or video ({tail[0][:160]}).")
    return parts, duration


def _fetch_to(rec: InboxRecording, path: str) -> None:
    """Write the recording's audio to `path`: kept bytes, a link, or the Drive file."""
    if rec.data:
        with open(path, "wb") as f:
            f.write(rec.data)
        return
    if rec.source == "drive" and rec.source_ref:
        token = _drive_token()
        url = f"https://www.googleapis.com/drive/v3/files/{rec.source_ref}?alt=media&supportsAllDrives=true"
        _download(httpx.Client(timeout=httpx.Timeout(60, connect=15)), url, path, {"Authorization": f"Bearer {token}"})
        return
    if rec.audio_url:
        from app.services.fetch import http

        http.check_url_allowed(rec.audio_url)
        with http.client() as c:
            c.timeout = httpx.Timeout(60, connect=15)
            _download(c, rec.audio_url, path, {})
        return
    raise InboxError("The audio for this recording is no longer available. Send it again.")


def _download(client: httpx.Client, url: str, path: str, headers: dict) -> None:
    got = 0
    with client.stream("GET", url, headers=headers) as r:
        if r.status_code != 200:
            raise InboxError(f"The recording couldn't be downloaded (HTTP {r.status_code}).")
        with open(path, "wb") as f:
            for chunk in r.iter_bytes(1024 * 1024):
                got += len(chunk)
                if got > MAX_DOWNLOAD_BYTES:
                    raise InboxError(f"The recording is over {MAX_DOWNLOAD_BYTES // 1024 // 1024 // 1024} GB.")
                f.write(chunk)


def process(rec_id: int) -> None:
    with session_factory() as db:
        rec = db.get(InboxRecording, rec_id)
        if rec is None or rec.status not in ("queued", "transcribing"):
            return
        rec.status, rec.step, rec.error = "transcribing", "getting the audio", None
        db.commit()
        try:
            _transcribe(db, rec)
        except InboxError as e:
            db.rollback()
            _fail(db, rec_id, str(e))
        except Exception as e:  # noqa: BLE001 - a recording must always end, or the inbox spins forever
            log.exception("Inbox recording %s failed", rec_id)
            db.rollback()
            _fail(db, rec_id, f"Something went wrong: {type(e).__name__}: {str(e)[:300]}")


def _fail(db: Session, rec_id: int, error: str) -> None:
    rec = db.get(InboxRecording, rec_id)
    rec.status, rec.step, rec.error, rec.finished_at = "failed", None, error, _now()
    db.commit()


def _transcribe(db: Session, rec: InboxRecording) -> None:
    corrections = rec_svc.load_corrections(db)
    vocab = rec_svc.vocabulary(corrections)
    with tempfile.TemporaryDirectory(prefix="inbox-") as tmp:
        ext = (rec.filename or "").rsplit(".", 1)[-1].lower() if "." in (rec.filename or "") else "bin"
        src = os.path.join(tmp, f"source.{ext[:5]}")
        _fetch_to(rec, src)
        size = os.path.getsize(src)
        rec.size = size
        direct_mime = None
        if size <= speech.MAX_AUDIO_BYTES:
            try:
                direct_mime = speech.audio_type(rec.filename or src, rec.mime_type)
            except speech.BadAudio:
                direct_mime = None  # e.g. a video: ffmpeg takes the sound out
        if direct_mime and not (rec.mime_type or "").startswith("video/"):
            paths, duration = [src], rec.duration_seconds
            mimes = [direct_mime]
        else:
            rec.step = "cutting into parts"
            db.commit()
            out = os.path.join(tmp, "parts")
            os.makedirs(out)
            paths, duration = split_audio(src, out)
            mimes = ["audio/ogg"] * len(paths)
        rec.parts_total, rec.duration_seconds = len(paths), duration or rec.duration_seconds
        db.commit()
        texts = [rec.text] if rec.text and rec.parts_done else []
        for i in range(rec.parts_done, len(paths)):
            rec.step = f"transcribing part {i + 1} of {len(paths)}" if len(paths) > 1 else "transcribing"
            db.commit()
            with open(paths[i], "rb") as f:
                audio = f.read()
            try:
                text, model = speech.transcribe(
                    audio, os.path.basename(paths[i]), mimes[i], vocab, timed=True, offset_seconds=i * PART_SECONDS
                )
            except speech.BadAudio as e:
                raise InboxError(str(e)) from e
            except speech.SpeechError as e:
                if "rate limited" in str(e).lower():
                    raise InboxError(RATE_HINT.format(next=i + 1)) from e
                raise InboxError(str(e)) from e
            text, _ = rec_svc.apply_corrections(text, corrections)
            texts.append(text.strip())
            rec.text = "\n\n".join(t for t in texts if t)
            rec.parts_done = i + 1
            rec.transcribed_with = model
            db.commit()
    rec.status, rec.step, rec.finished_at = "done", None, _now()
    rec.data = None  # the transcript is what's kept; the audio stays with whoever recorded it
    if not rec.text.strip():
        rec.status, rec.error = "failed", "No speech was found in this recording."
    db.commit()


def retry(db: Session, rec: InboxRecording) -> None:
    if rec.status in ("queued", "transcribing"):
        raise InboxError("It's already being transcribed.")
    if rec.status == "done":
        raise InboxError("It's already transcribed.")
    rec.status, rec.error, rec.step = "queued", None, None
    db.commit()
    start(rec.id)


def move_to_workspace(db: Session, rec: InboxRecording, ws: Workspace) -> WorkspaceItem:
    if rec.status != "done" or not rec.text.strip():
        raise InboxError("Only a finished transcript can be moved into a workspace.")
    meta = {"duration_seconds": rec.duration_seconds, "transcribed_with": [rec.transcribed_with] if rec.transcribed_with else [],
            "from_inbox": rec.source}
    item = WorkspaceItem(
        workspace_id=ws.id, kind="transcript", title=rec.title, filename=rec.filename, mime_type=rec.mime_type, size=rec.size,
        text=rec.text, status="ready", enabled=True, meta=meta,
    )
    db.add(item)
    db.flush()
    rec.workspace_id, rec.item_id = ws.id, item.id
    ws.updated_at = utcnow()
    db.commit()
    return item


# ---- Google Drive folder ---------------------------------------------------------------------------------


def drive_enabled() -> bool:
    s = get_settings()
    return bool(s.drive_inbox_folder_id.strip() and s.drive_service_account_json.strip())


def _drive_token() -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    raw = get_settings().drive_service_account_json.strip()
    try:
        info = json.loads(raw) if raw.startswith("{") else json.load(open(raw, encoding="utf-8"))
        creds = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/drive.readonly"])
        creds.refresh(Request())
    except Exception as e:  # noqa: BLE001 - bad JSON, missing file, refused key
        raise InboxError(f"Google Drive refused the service account key ({type(e).__name__}). Check DRIVE_SERVICE_ACCOUNT_JSON.") from e
    return creds.token


def check_drive(db: Session, http: httpx.Client | None = None) -> int:
    """Add new audio and video files from the Drive folder. Returns how many were added."""
    folder = get_settings().drive_inbox_folder_id.strip()
    token = _drive_token()
    client = http or httpx.Client(timeout=30)
    params = {
        "q": f"'{folder}' in parents and trashed = false",
        "fields": "files(id,name,mimeType,size,createdTime)",
        "orderBy": "createdTime desc",
        "pageSize": "100",
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
    }
    r = client.get("https://www.googleapis.com/drive/v3/files", params=params, headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 404:
        raise InboxError("The Drive folder wasn't found. Share it with the service account's email and check DRIVE_INBOX_FOLDER_ID.")
    if r.status_code != 200:
        raise InboxError(f"Google Drive answered HTTP {r.status_code}.")
    added = 0
    for f in r.json().get("files") or []:
        if not is_media(f.get("name"), f.get("mimeType")):
            continue
        size = int(f["size"]) if str(f.get("size") or "").isdigit() else None
        if size and size > MAX_DOWNLOAD_BYTES:
            continue
        created = None
        try:
            created = datetime.fromisoformat(str(f.get("createdTime")).replace("Z", "+00:00"))
        except ValueError:
            pass
        _, new = receive(
            db, source="drive", source_ref=f["id"], title=f.get("name") or "Drive recording", filename=f.get("name"),
            mime_type=f.get("mimeType"), size=size, sender="Google Drive folder", recorded_at=created,
        )
        added += int(new)
    return added


# ---- Email folder ----------------------------------------------------------------------------------------


def _imap_settings() -> dict:
    s = get_settings()
    return {
        "host": s.recordings_imap_host or s.newsletter_imap_host,
        "port": s.recordings_imap_port or s.newsletter_imap_port,
        "user": s.recordings_imap_user or s.newsletter_imap_user,
        "password": s.recordings_imap_password or s.newsletter_imap_password,
        "folder": s.recordings_imap_folder,
    }


def email_enabled() -> bool:
    c = _imap_settings()
    return bool(c["folder"] and c["host"] and c["user"] and c["password"])


def recordings_from_message(msg) -> list[tuple[str, str, bytes]]:
    """(filename, mime, bytes) of the audio and video attachments of one email."""
    out = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        mime = part.get_content_type()
        if not is_media(name, mime):
            continue
        data = part.get_payload(decode=True) or b""
        if 0 < len(data) <= MAX_EMAIL_ATTACHMENT:
            out.append((name or f"recording.{mime.rsplit('/', 1)[-1]}", mime, data))
    return out


def check_email(db: Session) -> int:
    c = _imap_settings()
    since = (datetime.now(timezone.utc) - timedelta(days=EMAIL_LOOKBACK_DAYS)).strftime("%d-%b-%Y")
    try:
        conn = imaplib.IMAP4_SSL(c["host"], c["port"], timeout=30)
    except OSError as e:
        raise InboxError(f"Couldn't reach the mail server {c['host']}.") from e
    added = 0
    try:
        try:
            conn.login(c["user"], c["password"])
        except imaplib.IMAP4.error as e:
            raise InboxError("The mail server refused the login for the recordings folder.") from e
        status, _ = conn.select(c["folder"], readonly=True)
        if status != "OK":
            raise InboxError(f'The mailbox has no folder named "{c["folder"]}".')
        _, data = conn.search(None, "SINCE", since)
        for mid in (data[0] or b"").split()[-100:]:
            _, parts = conn.fetch(mid, "(BODY.PEEK[])")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw, policy=default_policy)
            ref = str(msg.get("Message-ID") or hashlib.sha1(raw[:4000]).hexdigest()).strip()
            sender = parseaddr(str(msg.get("From") or ""))[1]
            subject = str(msg.get("Subject") or "").strip()
            for i, (name, mime, blob) in enumerate(recordings_from_message(msg)):
                _, new = receive(
                    db, source="email", source_ref=f"{ref}#{i}"[:500], title=subject or name, filename=name, mime_type=mime,
                    data=blob, sender=sender[:200] or None,
                )
                added += int(new)
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
    return added


def check_all(db: Session, force: bool = False) -> dict:
    """Look for new recordings in Drive and email. Without `force`, at most every CHECK_EVERY_SECONDS."""
    result = {"drive": {"enabled": drive_enabled(), "added": 0, "error": None},
              "email": {"enabled": email_enabled(), "added": 0, "error": None}, "checked": False}
    with _check_lock:
        if not force and time.monotonic() - _last_check["at"] < CHECK_EVERY_SECONDS:
            return result
        _last_check["at"] = time.monotonic()
    result["checked"] = True
    for name, enabled, check in (("drive", drive_enabled(), check_drive), ("email", email_enabled(), check_email)):
        if not enabled:
            continue
        try:
            result[name]["added"] = check(db)
        except InboxError as e:
            result[name]["error"] = str(e)
        except Exception as e:  # noqa: BLE001 - network trouble must not break the inbox page
            log.warning("Checking %s for recordings failed: %s", name, e)
            result[name]["error"] = f"Couldn't check {name}: {type(e).__name__}"
    return result


def start_auto_check() -> bool:
    """Check Drive and email every AUTO_CHECK_SECONDS in the API itself (no outside scheduler needed).

    Only while the server is awake: on a sleeping free Render service, the next visit wakes it and opening the
    inbox checks straight away. Recordings sent with an API key don't wait for this; they start at once.
    """
    if not (drive_enabled() or email_enabled()):
        return False

    def loop() -> None:
        time.sleep(60)  # let the server finish starting
        while True:
            try:
                with session_factory() as db:
                    out = check_all(db)
                added = out["drive"]["added"] + out["email"]["added"]
                if added:
                    log.info("Recordings inbox: %s new recording(s) found", added)
            except Exception as e:  # noqa: BLE001 - keep checking next hour
                log.warning("Recordings inbox check failed: %s", e)
            time.sleep(AUTO_CHECK_SECONDS)

    threading.Thread(target=loop, name="inbox-auto-check", daemon=True).start()
    return True
