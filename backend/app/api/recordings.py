"""Record & transcribe: speech to text, AI polish and edits, master corrections, saved transcripts."""

import base64
import binascii
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import Recording
from app.services import recordings as svc
from app.services.llm import speech
from app.services.llm.router import LLMError

router = APIRouter(prefix="/api/recordings", tags=["recordings"], dependencies=[Depends(require_admin)])

MAX_BODY_CHARS = svc.MAX_TEXT_CHARS * 2  # saved transcripts may be longer than what the AI edits at once


class Correction(BaseModel):
    wrong: str = Field(max_length=120)
    right: str = Field(max_length=120)


class AppliedCorrection(Correction):
    count: int


class CorrectionsIn(BaseModel):
    items: list[Correction] = Field(max_length=svc.MAX_CORRECTIONS)


class AudioIn(BaseModel):
    filename: str = Field("recording.webm", max_length=300)
    mime_type: str | None = Field(None, max_length=100)
    data_base64: str
    language: str | None = Field(None, max_length=10, pattern=r"^[a-z]{2,3}$")


class TranscribeOut(BaseModel):
    text: str
    model: str
    corrections: list[AppliedCorrection]


class TextIn(BaseModel):
    text: str = Field(max_length=MAX_BODY_CHARS)


class ReviseIn(TextIn):
    instruction: str = Field(min_length=1, max_length=1500)


class EditOut(BaseModel):
    text: str
    summary_of_changes: str
    model: str | None = None
    corrections: list[AppliedCorrection]


class RecordingIn(BaseModel):
    title: str = Field("", max_length=300)
    body: str = Field(max_length=MAX_BODY_CHARS)
    origin: str = Field("recording", pattern="^(recording|upload|typed)$")
    duration_seconds: int | None = Field(None, ge=0, le=24 * 3600)


class RecordingPatch(BaseModel):
    title: str | None = Field(None, max_length=300)
    body: str | None = Field(None, max_length=MAX_BODY_CHARS)
    duration_seconds: int | None = Field(None, ge=0, le=24 * 3600)


class RecordingSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    origin: str
    duration_seconds: int | None
    words: int
    preview: str
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        # SQLite hands back naive datetimes; without an offset the browser would read them as local time.
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v


class RecordingOut(RecordingSummary):
    body: str


def _summary(r: Recording, full: bool = False) -> dict:
    body = r.body or ""
    out = {
        "id": r.id,
        "title": r.title,
        "origin": r.origin,
        "duration_seconds": r.duration_seconds,
        "words": len(body.split()),
        "preview": " ".join(body.split())[:180],
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }
    if full:
        out["body"] = body
    return out


def _title(title: str, body: str) -> str:
    title = title.strip()
    if title:
        return title
    first = " ".join(body.split()[:8])
    return (first[:80] + "…") if first else "Untitled transcript"


def _get(db: Session, recording_id: int) -> Recording:
    r = db.get(Recording, recording_id)
    if r is None:
        raise HTTPException(404, "That transcript was deleted or doesn't exist.")
    return r


# ---- Speech to text and AI edits -------------------------------------------------------------------------


@router.post("/transcribe", response_model=TranscribeOut)
def transcribe(body: AudioIn, db: Session = Depends(get_db)):
    if len(body.data_base64) > speech.MAX_AUDIO_BYTES * 4 // 3 + 64:
        raise HTTPException(413, f"That audio is over {speech.MAX_AUDIO_BYTES // 1024 // 1024} MB. Split it, or record it on this page.")
    try:
        audio = base64.b64decode(body.data_base64.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, "The audio could not be read. Try again.") from e
    corrections = svc.load_corrections(db)
    try:
        mime = speech.audio_type(body.filename, body.mime_type)
        text, model = speech.transcribe(audio, body.filename, mime, svc.vocabulary(corrections), body.language)
    except speech.BadAudio as e:
        raise HTTPException(422, str(e)) from e
    except speech.SpeechError as e:
        raise HTTPException(503, str(e)) from e
    text, applied = svc.apply_corrections(text, corrections)
    return TranscribeOut(text=text, model=model, corrections=applied)


@router.post("/polish", response_model=EditOut)
def polish(body: TextIn, db: Session = Depends(get_db)):
    try:
        return svc.polish_transcript(db, body.text)
    except svc.TextTooLong as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(503, f"The AI couldn't polish the transcript: {e}") from e


@router.post("/revise", response_model=EditOut)
def revise(body: ReviseIn, db: Session = Depends(get_db)):
    try:
        return svc.revise_transcript(db, body.text, body.instruction)
    except svc.TextTooLong as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(503, f"The AI couldn't make that change: {e}") from e


# ---- Master corrections ----------------------------------------------------------------------------------


@router.get("/corrections", response_model=list[Correction])
def get_corrections(db: Session = Depends(get_db)):
    return svc.load_corrections(db)


@router.put("/corrections", response_model=list[Correction])
def put_corrections(body: CorrectionsIn, db: Session = Depends(get_db)):
    return svc.save_corrections(db, [c.model_dump() for c in body.items])


@router.post("/corrections/apply", response_model=EditOut)
def apply_corrections(body: TextIn, db: Session = Depends(get_db)):
    text, applied = svc.apply_corrections(body.text, svc.load_corrections(db))
    n = sum(c["count"] for c in applied)
    summary = f"Fixed {n} word{'s' if n != 1 else ''}." if n else "Nothing to fix: the transcript already uses the house spellings."
    return EditOut(text=text, summary_of_changes=summary, corrections=applied)


# ---- Saved transcripts -----------------------------------------------------------------------------------


@router.get("", response_model=list[RecordingSummary])
def list_recordings(db: Session = Depends(get_db)):
    rows = db.scalars(select(Recording).order_by(Recording.updated_at.desc(), Recording.id.desc()).limit(200))
    return [_summary(r) for r in rows]


@router.get("/{recording_id}", response_model=RecordingOut)
def get_recording(recording_id: int, db: Session = Depends(get_db)):
    return _summary(_get(db, recording_id), full=True)


@router.post("", response_model=RecordingOut, status_code=201)
def create_recording(body: RecordingIn, db: Session = Depends(get_db)):
    if not body.body.strip():
        raise HTTPException(422, "There is nothing to save yet: the transcript is empty.")
    r = Recording(title=_title(body.title, body.body), body=body.body, origin=body.origin, duration_seconds=body.duration_seconds)
    db.add(r)
    db.commit()
    return _summary(r, full=True)


@router.patch("/{recording_id}", response_model=RecordingOut)
def update_recording(recording_id: int, body: RecordingPatch, db: Session = Depends(get_db)):
    r = _get(db, recording_id)
    if body.body is not None:
        if not body.body.strip():
            raise HTTPException(422, "The transcript is empty. Delete it instead if you no longer need it.")
        r.body = body.body
    if body.title is not None:
        r.title = _title(body.title, r.body)
    if body.duration_seconds is not None:
        r.duration_seconds = body.duration_seconds
    db.commit()
    return _summary(r, full=True)


@router.delete("/{recording_id}", status_code=204)
def delete_recording(recording_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, recording_id))
    db.commit()
