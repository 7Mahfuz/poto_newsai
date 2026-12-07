"""Recordings inbox (for editors) and the ingest API (for recorders, phone apps and automations)."""

import base64
import binascii
import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db
from app.models import IngestToken, InboxRecording, Workspace
from app.services import inbox as svc

router = APIRouter(prefix="/api/inbox", tags=["inbox"], dependencies=[Depends(require_admin)])
public = APIRouter(prefix="/api/ingest", tags=["ingest"])

MAX_INLINE_BYTES = 25 * 1024 * 1024


def _utc(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


class InboxOut(BaseModel):
    id: int
    title: str
    source: str
    sender: str | None
    filename: str | None
    size: int | None
    status: str
    step: str | None
    error: str | None
    words: int
    preview: str
    parts_done: int
    parts_total: int | None
    duration_seconds: int | None
    transcribed_with: str | None
    workspace_id: int | None
    item_id: int | None
    recorded_at: datetime | None
    received_at: datetime

    @field_validator("recorded_at", "received_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class InboxFull(InboxOut):
    text: str


class InboxList(BaseModel):
    items: list[InboxOut]
    drive_enabled: bool
    email_enabled: bool
    ffmpeg: bool
    check: dict | None = None


class TokenOut(BaseModel):
    id: int
    name: str
    prefix: str
    active: bool
    created_at: datetime
    last_used_at: datetime | None

    @field_validator("created_at", "last_used_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class NewTokenOut(TokenOut):
    token: str


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MoveIn(BaseModel):
    workspace_id: int | None = None
    new_workspace_title: str | None = Field(None, max_length=300)


class IngestIn(BaseModel):
    title: str | None = Field(None, max_length=300)
    filename: str | None = Field(None, max_length=300)
    mime_type: str | None = Field(None, max_length=100)
    data_base64: str | None = None
    audio_url: str | None = Field(None, max_length=2000)
    transcript_text: str | None = Field(None, max_length=500_000)
    recorded_at: datetime | None = None
    external_id: str | None = Field(None, max_length=300)  # the app's own id: sending it twice adds it once


def _out(r: InboxRecording, full: bool = False) -> dict:
    text = r.text or ""
    out = {
        "id": r.id, "title": r.title, "source": r.source, "sender": r.sender, "filename": r.filename, "size": r.size,
        "status": r.status, "step": r.step, "error": r.error, "words": len(text.split()), "preview": " ".join(text.split())[:240],
        "parts_done": r.parts_done or 0, "parts_total": r.parts_total, "duration_seconds": r.duration_seconds,
        "transcribed_with": r.transcribed_with, "workspace_id": r.workspace_id, "item_id": r.item_id,
        "recorded_at": r.recorded_at, "received_at": r.received_at,
    }
    if full:
        out["text"] = text
    return out


def _get(db: Session, rec_id: int) -> InboxRecording:
    r = db.get(InboxRecording, rec_id)
    if r is None:
        raise HTTPException(404, "That recording was deleted.")
    return r


# ---- Editors ---------------------------------------------------------------------------------------------


@router.get("", response_model=InboxList)
def list_inbox(check: bool = False, show_filed: bool = False, db: Session = Depends(get_db)):
    """The inbox. With check=1, Drive and email are looked at too (at most every two minutes)."""
    result = svc.check_all(db) if check else None
    stmt = select(InboxRecording)
    if not show_filed:
        stmt = stmt.where(InboxRecording.workspace_id.is_(None))
    rows = db.scalars(stmt.order_by(InboxRecording.received_at.desc(), InboxRecording.id.desc()).limit(200))
    return {
        "items": [_out(r) for r in rows], "drive_enabled": svc.drive_enabled(), "email_enabled": svc.email_enabled(),
        "ffmpeg": svc.ffmpeg_exe() is not None, "check": result,
    }


@router.post("/check")
def check_now(db: Session = Depends(get_db)):
    return svc.check_all(db, force=True)


@router.get("/tokens", response_model=list[TokenOut])
def list_tokens(db: Session = Depends(get_db)):
    return list(db.scalars(select(IngestToken).order_by(IngestToken.id.desc())))


@router.post("/tokens", response_model=NewTokenOut, status_code=201)
def create_token(body: TokenIn, db: Session = Depends(get_db)):
    row, plain = svc.create_token(db, body.name)
    return {**TokenOut.model_validate(row, from_attributes=True).model_dump(), "token": plain}


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_token(token_id: int, db: Session = Depends(get_db)):
    row = db.get(IngestToken, token_id)
    if row is None:
        raise HTTPException(404, "That key was already removed.")
    db.delete(row)
    db.commit()


@router.get("/{rec_id}", response_model=InboxFull)
def get_recording(rec_id: int, db: Session = Depends(get_db)):
    return _out(_get(db, rec_id), full=True)


@router.post("/{rec_id}/retry", response_model=InboxOut)
def retry(rec_id: int, db: Session = Depends(get_db)):
    r = _get(db, rec_id)
    try:
        svc.retry(db, r)
    except svc.InboxError as e:
        raise HTTPException(409, str(e)) from e
    return _out(r)


@router.post("/{rec_id}/move")
def move(rec_id: int, body: MoveIn, db: Session = Depends(get_db)):
    r = _get(db, rec_id)
    if body.workspace_id:
        ws = db.get(Workspace, body.workspace_id)
        if ws is None:
            raise HTTPException(404, "That workspace was deleted.")
    else:
        title = (body.new_workspace_title or "").strip() or r.title
        ws = Workspace(title=title[:300], speakers=[], archived=False)
        db.add(ws)
        db.flush()
    try:
        item = svc.move_to_workspace(db, r, ws)
    except svc.InboxError as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e
    return {"workspace_id": ws.id, "item_id": item.id}


@router.delete("/{rec_id}", status_code=204)
def delete_recording(rec_id: int, db: Session = Depends(get_db)):
    r = _get(db, rec_id)
    if r.status == "transcribing":
        raise HTTPException(409, "It's being transcribed right now. Delete it when it's finished.")
    db.delete(r)
    db.commit()


# ---- Recorders, phone apps, automations --------------------------------------------------------------------


@public.post("/recordings", status_code=202)
def ingest(body: IngestIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """Send a recording to the newsroom inbox. Authorization: Bearer <key from Settings → Recordings inbox>.

    Send ONE of: data_base64 (audio or video, up to 25 MB), audio_url (a public link, up to 1 GB), or
    transcript_text (when the recorder's app already transcribed it)."""
    token = svc.check_token(db, authorization)
    if token is None:
        raise HTTPException(401, "Missing or wrong key. Create one in NewsAI: Workspace → Recordings inbox → Keys.")
    data = None
    if body.data_base64:
        if len(body.data_base64) > MAX_INLINE_BYTES * 4 // 3 + 64:
            raise HTTPException(413, "The audio is over 25 MB. Send a link to it as audio_url instead.")
        try:
            data = base64.b64decode(body.data_base64.split(",", 1)[-1], validate=True)
        except (binascii.Error, ValueError) as e:
            raise HTTPException(422, "data_base64 isn't valid base64.") from e
    if body.audio_url and not body.audio_url.lower().startswith(("http://", "https://")):
        raise HTTPException(422, "audio_url must be an http(s) link.")
    filename = (body.filename or "").strip() or None
    if (data or body.audio_url) and filename and not svc.is_media(filename, body.mime_type):
        raise HTTPException(415, "That doesn't look like audio or video. Send MP3, M4A, WAV, WebM, OGG, FLAC, MP4 or MOV.")
    try:
        rec, created = svc.receive(
            db, source="api", title=body.title or filename or f"Recording from {token.name}", filename=filename,
            mime_type=body.mime_type, data=data, audio_url=body.audio_url, text=body.transcript_text,
            source_ref=f"{token.id}:{body.external_id}" if body.external_id else None, sender=token.name,
            recorded_at=body.recorded_at,
        )
    except svc.InboxError as e:
        raise HTTPException(422, str(e)) from e
    return {"id": rec.id, "status": rec.status, "duplicate": not created}


@public.post("/check")
def scheduled_check(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """For a scheduled job (GitHub Actions): look in Drive and email. Uses PIPELINE_TRIGGER_TOKEN."""
    expected = get_settings().pipeline_trigger_token
    given = (authorization or "")[7:].strip() if (authorization or "").lower().startswith("bearer ") else ""
    if not expected or not hmac.compare_digest(given, expected):
        raise HTTPException(401, "Wrong or missing token.")
    return svc.check_all(db, force=True)
