"""Live Event Desk: record an event a minute at a time, see newsworthy moments as they happen, and get the story
drafted the moment it ends. Built on the editorial workspace (the recording is one of its transcripts)."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import workspaces as ws_api
from app.auth import require_admin
from app.db import get_db
from app.services import live as svc
from app.services.llm.router import LLMError

router = APIRouter(prefix="/api/live", tags=["live"], dependencies=[Depends(require_admin)])


class StartIn(BaseModel):
    speakers: bool = False
    language: str | None = Field(None, max_length=10)
    title: str | None = Field(None, max_length=300)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    at_seconds: float | None = Field(None, ge=0)


class StarIn(BaseModel):
    starred: bool


class StoryIn(BaseModel):
    note: str | None = Field(None, max_length=800)
    tone: str = Field("neutral", pattern="^(neutral|explanatory|brief|detailed)$")


def _state(it, new_text: str = "", moments: list | None = None, moments_error: str | None = None) -> dict:
    meta = it.meta or {}
    return {
        "item_id": it.id,
        "status": it.status,
        "parts_done": int(meta.get("parts_done") or 0),
        "words": len((it.text or "").split()),
        "new_text": new_text,
        "text": it.text or "",
        "moments": meta.get("moments") or [],
        "new_moments": moments or [],
        "moments_error": moments_error,
        "warning": meta.get("warning"),
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
    }


def _moments(db: Session, ws, it, new_text: str, at: float | None) -> tuple[list, str | None]:
    """Moments never stop the recording: when the AI is busy the text is still kept, and the next minute is looked at."""
    try:
        return svc.find_moments(db, ws, it, new_text, at), None
    except LLMError:
        db.rollback()
        return [], "The AI was busy, so this minute wasn't checked for moments. The transcript is safe."


def _get(db: Session, ws_id: int, item_id: int):
    ws = ws_api._get(db, ws_id)
    try:
        return ws, svc.live_item(db, ws, item_id)
    except svc.LiveError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/{ws_id}/start", status_code=201)
def start(ws_id: int, body: StartIn, db: Session = Depends(get_db)):
    ws = ws_api._get(db, ws_id)
    return _state(svc.start(db, ws, speakers=body.speakers, language=body.language, title=body.title))


@router.get("/{ws_id}/items/{item_id}")
def get_state(ws_id: int, item_id: int, db: Session = Depends(get_db)):
    _, it = _get(db, ws_id, item_id)
    return _state(it)


@router.post("/{ws_id}/items/{item_id}/parts")
def add_part(ws_id: int, item_id: int, body: ws_api.PartIn, request: Request, db: Session = Depends(get_db)):
    """One minute of audio: transcribed, added to the transcript, then checked for moments."""
    ws, it = _get(db, ws_id, item_id)
    before = len(it.text or "")
    ws_api.add_part(ws_id, item_id, body, request, db)  # transcribes, applies corrections, keeps speakers
    db.refresh(it)
    new_text = (it.text or "")[before:].strip()
    moments, err = _moments(db, ws, it, new_text, body.offset_seconds)
    return _state(it, new_text, moments, err)


@router.post("/{ws_id}/items/{item_id}/notes")
def add_note(ws_id: int, item_id: int, body: NoteIn, db: Session = Depends(get_db)):
    """A typed note, or a pasted stretch of transcript (when there's no microphone): added, then checked for moments."""
    ws, it = _get(db, ws_id, item_id)
    try:
        line = svc.append_note(db, it, body.text, body.at_seconds)
    except svc.LiveError as e:
        raise HTTPException(409, str(e)) from e
    moments, err = _moments(db, ws, it, line, body.at_seconds)
    return _state(it, line, moments, err)


@router.patch("/{ws_id}/items/{item_id}/moments/{moment_id}")
def star_moment(ws_id: int, item_id: int, moment_id: str, body: StarIn, db: Session = Depends(get_db)):
    _, it = _get(db, ws_id, item_id)
    try:
        return svc.star(db, it, moment_id, body.starred)
    except svc.LiveError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/{ws_id}/items/{item_id}/finish")
def finish(ws_id: int, item_id: int, db: Session = Depends(get_db)):
    _, it = _get(db, ws_id, item_id)
    return _state(svc.finish(db, it))


@router.post("/{ws_id}/items/{item_id}/story", status_code=202)
def write_story(ws_id: int, item_id: int, body: StoryIn, request: Request, db: Session = Depends(get_db)):
    """Write the article from the workspace (this recording included), focused on the starred moments."""
    _, it = _get(db, ws_id, item_id)
    if it.status == "transcribing":
        svc.finish(db, it)
    return ws_api.write_article(ws_id, ws_api.ArticleIn(note=svc.story_note(it, body.note), tone=body.tone), request, db)
