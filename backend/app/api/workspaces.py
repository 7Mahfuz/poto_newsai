"""Editorial workspace: conversations per event, attached material, long recordings, chat, speakers, quotes,
articles and revisions."""

import base64
import binascii
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.transcripts import MAX_IMAGE_BYTES, _image_type, _public_base
from app.auth import require_admin
from app.db import get_db
from app.models import DraftJob, GeneratedArticle, Recording, Upload, Workspace, WorkspaceItem, WorkspaceMessage, utcnow
from app.services import documents
from app.services import draft_jobs
from app.services import recordings as rec_svc
from app.services import workspace as svc
from app.services.llm import speech
from app.services.llm.router import LLMError
from app.services.writer import TONE_NOTES

DEFAULT_TITLE_PREFIX = "New workspace, "
router = APIRouter(prefix="/api/workspaces", tags=["workspaces"], dependencies=[Depends(require_admin)])

MAX_TEXT = documents.MAX_TEXT_CHARS


def _utc(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


# ---- Shapes ----------------------------------------------------------------------------------------------


class WorkspaceIn(BaseModel):
    title: str = Field("", max_length=300)
    event_title: str | None = Field(None, max_length=300)
    organization: str | None = Field(None, max_length=300)
    event_date: date | None = None
    location: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=5000)


class WorkspacePatch(WorkspaceIn):
    title: str | None = Field(None, max_length=300)
    archived: bool | None = None


class Speaker(BaseModel):
    label: str = Field("", max_length=60)
    name: str = Field("", max_length=120)
    role: str = Field("", max_length=200)


class SpeakersIn(BaseModel):
    speakers: list[Speaker] = Field(max_length=60)


class FileIn(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    data_base64: str


class TextItemIn(BaseModel):
    title: str = Field("", max_length=300)
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    kind: str = Field("note", pattern="^(note|transcript|document)$")


class FromRecordingIn(BaseModel):
    recording_id: int


class ItemPatch(BaseModel):
    title: str | None = Field(None, max_length=300)
    enabled: bool | None = None
    kind: str | None = Field(None, pattern="^(note|transcript|document)$")
    text: str | None = Field(None, max_length=MAX_TEXT)


class MediaIn(BaseModel):
    filename: str = Field(min_length=1, max_length=300)
    size: int = Field(ge=0)
    parts_total: int = Field(ge=1, le=400)
    duration_seconds: int | None = Field(None, ge=0, le=24 * 3600)
    speakers: bool = False  # label who is speaking (Gemini first) instead of the fastest transcription
    language: str | None = Field(None, max_length=10, pattern=r"^[a-z]{2,3}$")


class PartIn(BaseModel):
    n: int = Field(ge=1)
    offset_seconds: float = Field(0, ge=0)
    mime_type: str | None = Field(None, max_length=100)
    data_base64: str


class FinishIn(BaseModel):
    stopped: bool = False  # the editor stopped before every part was sent


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=svc.MAX_MESSAGE_CHARS)


class QuotesIn(BaseModel):
    focus: str | None = Field(None, max_length=300)


class ArticleIn(BaseModel):
    note: str | None = Field(None, max_length=2000)
    tone: str = Field("neutral", pattern="^(" + "|".join(TONE_NOTES) + ")$")


class ReviseIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)


class ItemOut(BaseModel):
    id: int
    n: int
    kind: str
    title: str
    filename: str | None
    mime_type: str | None
    size: int | None
    status: str
    enabled: bool
    chars: int
    words: int
    preview: str
    upload_url: str | None
    recording_id: int | None
    meta: dict
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class ItemFull(ItemOut):
    text: str


class MessageOut(BaseModel):
    id: int
    role: str
    kind: str
    content: str
    model: str | None
    article_id: int | None
    meta: dict
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class DraftOut(BaseModel):
    job_id: int
    status: str
    step: str | None
    error: str | None
    article_id: int | None
    headline: str | None
    article_status: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class WorkspaceSummary(BaseModel):
    id: int
    title: str
    event_title: str | None
    organization: str | None
    event_date: date | None
    location: str | None
    archived: bool
    items: int
    messages: int
    updated_at: datetime
    created_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _tz(cls, v):
        return _utc(v)


class WorkspaceOut(WorkspaceSummary):
    notes: str | None
    speakers: list[Speaker]
    item_list: list[ItemOut]
    message_list: list[MessageOut]
    drafts: list[DraftOut]


# ---- Helpers ---------------------------------------------------------------------------------------------


def _get(db: Session, ws_id: int) -> Workspace:
    ws = db.get(Workspace, ws_id)
    if ws is None:
        raise HTTPException(404, "That workspace was deleted or doesn't exist.")
    return ws


def _item(db: Session, ws: Workspace, item_id: int) -> WorkspaceItem:
    it = db.get(WorkspaceItem, item_id)
    if it is None or it.workspace_id != ws.id:
        raise HTTPException(404, "That material was removed or doesn't exist.")
    return it


def _item_out(it: WorkspaceItem, n: int, request: Request | None, full: bool = False) -> dict:
    text = it.text or ""
    out = {
        "id": it.id, "n": n, "kind": it.kind, "title": it.title, "filename": it.filename, "mime_type": it.mime_type,
        "size": it.size, "status": it.status, "enabled": it.enabled, "chars": len(text), "words": len(text.split()),
        "preview": " ".join(text.split())[:240],
        "upload_url": f"{_public_base(request)}/api/uploads/{it.upload_id}" if it.upload_id and request else None,
        "recording_id": it.recording_id, "meta": it.meta or {}, "created_at": it.created_at,
    }
    if full:
        out["text"] = text
    return out


def _msg_out(m: WorkspaceMessage) -> dict:
    return {
        "id": m.id, "role": m.role, "kind": m.kind, "content": m.content, "model": m.model, "article_id": m.article_id,
        "meta": m.meta or {}, "created_at": m.created_at,
    }


def _counts(db: Session, ws_ids: list[int]) -> tuple[dict, dict]:
    if not ws_ids:
        return {}, {}
    items = dict(db.execute(
        select(WorkspaceItem.workspace_id, func.count()).where(WorkspaceItem.workspace_id.in_(ws_ids)).group_by(WorkspaceItem.workspace_id)
    ).all())
    msgs = dict(db.execute(
        select(WorkspaceMessage.workspace_id, func.count()).where(WorkspaceMessage.workspace_id.in_(ws_ids)).group_by(WorkspaceMessage.workspace_id)
    ).all())
    return items, msgs


def _summary(ws: Workspace, items: int, messages: int) -> dict:
    return {
        "id": ws.id, "title": ws.title, "event_title": ws.event_title, "organization": ws.organization,
        "event_date": ws.event_date, "location": ws.location, "archived": ws.archived, "items": items,
        "messages": messages, "updated_at": ws.updated_at, "created_at": ws.created_at,
    }


def _full(db: Session, ws: Workspace, request: Request) -> dict:
    draft_jobs.mark_stale(db)
    items = svc.items_of(db, ws)
    messages = svc.messages_of(db, ws)
    jobs = list(db.scalars(select(DraftJob).where(DraftJob.workspace_id == ws.id).order_by(DraftJob.id.desc()).limit(30)))
    statuses = dict(db.execute(
        select(GeneratedArticle.id, GeneratedArticle.status).where(GeneratedArticle.id.in_([j.article_id for j in jobs if j.article_id]))
    ).all()) if jobs else {}
    out = _summary(ws, len(items), len(messages))
    out.update(
        notes=ws.notes,
        speakers=svc.clean_speakers(ws.speakers or []),
        item_list=[_item_out(it, n, request) for n, it in enumerate(items, 1)],
        message_list=[_msg_out(m) for m in messages],
        drafts=[{
            "job_id": j.id, "status": j.status, "step": j.step, "error": j.error, "article_id": j.article_id,
            "headline": j.headline, "article_status": statuses.get(j.article_id), "created_at": j.created_at,
        } for j in jobs],
    )
    return out


def _decode(data_base64: str, limit: int, what: str) -> bytes:
    if len(data_base64) > limit * 4 // 3 + 64:
        raise HTTPException(413, f"That {what} is over {limit // 1024 // 1024} MB.")
    try:
        return base64.b64decode(data_base64.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, f"The {what} couldn't be read. Try choosing it again.") from e


def _title_from(filename: str) -> str:
    stem = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return (stem[:300] or "Untitled").strip()


def _touch(ws: Workspace) -> None:
    ws.updated_at = utcnow()


def _llm_error(e: Exception, doing: str) -> HTTPException:
    msg = str(e)
    low = msg.lower()
    if ("rate" in low and "limit" in low) or "429" in msg or "quota" in low:
        return HTTPException(503, f"The AI is busy right now (free-plan limit), so it couldn't {doing}. Wait a minute and try again.")
    if msg.count("not configured") >= 3:  # every provider in the route is missing
        return HTTPException(503, "No AI service is set up on the server (GEMINI_API_KEYS, GROQ_API_KEYS, FREEMODEL_API_KEYS, BYNARA_API_KEYS, TOKENHARBOR_API_KEYS or OPENROUTER_API_KEYS).")
    return HTTPException(503, f"The AI couldn't {doing}: {msg[:400]}")


# ---- Workspaces ------------------------------------------------------------------------------------------


@router.get("", response_model=list[WorkspaceSummary])
def list_workspaces(archived: bool = False, q: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Workspace).where(Workspace.archived.is_(archived))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Workspace.title.ilike(like) | Workspace.event_title.ilike(like) | Workspace.organization.ilike(like))
    rows = list(db.scalars(stmt.order_by(Workspace.updated_at.desc(), Workspace.id.desc()).limit(300)))
    items, msgs = _counts(db, [w.id for w in rows])
    return [_summary(w, items.get(w.id, 0), msgs.get(w.id, 0)) for w in rows]


@router.post("", response_model=WorkspaceOut, status_code=201)
def create_workspace(body: WorkspaceIn, request: Request, db: Session = Depends(get_db)):
    title = body.title.strip() or (body.event_title or "").strip() or f"{DEFAULT_TITLE_PREFIX}{date.today():%b} {date.today().day}"
    ws = Workspace(
        title=title[:300], event_title=(body.event_title or "").strip() or None, organization=(body.organization or "").strip() or None,
        event_date=body.event_date, location=(body.location or "").strip() or None, notes=(body.notes or "").strip() or None,
        speakers=[], archived=False,
    )
    db.add(ws)
    db.commit()
    return _full(db, ws, request)


@router.get("/{ws_id}", response_model=WorkspaceOut)
def get_workspace(ws_id: int, request: Request, db: Session = Depends(get_db)):
    return _full(db, _get(db, ws_id), request)


@router.patch("/{ws_id}", response_model=WorkspaceOut)
def update_workspace(ws_id: int, body: WorkspacePatch, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    data = body.model_dump(exclude_unset=True)
    if "title" in data:
        if not (data["title"] or "").strip():
            raise HTTPException(422, "Give the workspace a name.")
        ws.title = data["title"].strip()
    for key in ("event_title", "organization", "location", "notes"):
        if key in data:
            setattr(ws, key, (data[key] or "").strip() or None)
    if "event_date" in data:
        ws.event_date = data["event_date"]
    if "title" not in data and ws.event_title and ws.title.startswith(DEFAULT_TITLE_PREFIX):
        ws.title = ws.event_title  # still the placeholder name: the event's name says more in the list
    if "archived" in data and data["archived"] is not None:
        ws.archived = data["archived"]
    _touch(ws)
    db.commit()
    return _full(db, ws, request)


@router.delete("/{ws_id}", status_code=204)
def delete_workspace(ws_id: int, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    uploads = [it.upload_id for it in svc.items_of(db, ws) if it.upload_id]
    db.delete(ws)
    db.flush()
    for up_id in uploads:  # pictures nobody else uses (a draft may show one: those stay)
        up = db.get(Upload, up_id)
        if up is not None and not db.scalar(select(GeneratedArticle.id).where(GeneratedArticle.image_url.like(f"%{up_id}%")).limit(1)):
            db.delete(up)
    db.commit()


# ---- Materials -------------------------------------------------------------------------------------------


@router.post("/{ws_id}/items/file", response_model=ItemOut, status_code=201)
def add_file(ws_id: int, body: FileIn, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    data = _decode(body.data_base64, documents.MAX_FILE_BYTES, "file")
    try:
        ex = documents.extract(body.filename, data)
    except documents.DocumentError as e:
        raise HTTPException(422, str(e)) from e
    upload_id = None
    if ex.kind == "image" and len(data) <= MAX_IMAGE_BYTES and (ctype := _image_type(data)):
        # Kept so the article can use the photo (HEIC and very large pictures are only read, not shown).
        up = Upload(id=uuid.uuid4().hex, filename=body.filename[:300], content_type=ctype, size=len(data), data=data)
        db.add(up)
        upload_id = up.id
    it = WorkspaceItem(
        workspace_id=ws.id, kind=ex.kind, title=_title_from(body.filename), filename=body.filename[:300], mime_type=ex.mime_type,
        size=len(data), text=ex.text, status="ready", enabled=True, upload_id=upload_id, meta=ex.meta or {},
    )
    db.add(it)
    _touch(ws)
    db.commit()
    n = len(svc.items_of(db, ws))
    return _item_out(it, n, request)


@router.post("/{ws_id}/items/text", response_model=ItemOut, status_code=201)
def add_text(ws_id: int, body: TextItemIn, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "There is no text to add.")
    default = {"note": "Note", "transcript": "Pasted transcript", "document": "Pasted text"}[body.kind]
    title = body.title.strip() or (" ".join(text.split()[:8])[:80] or default)
    it = WorkspaceItem(workspace_id=ws.id, kind=body.kind, title=title, text=text, size=len(text), status="ready", enabled=True, meta={})
    db.add(it)
    _touch(ws)
    db.commit()
    return _item_out(it, len(svc.items_of(db, ws)), request)


@router.post("/{ws_id}/items/recording", response_model=ItemOut, status_code=201)
def add_saved_transcript(ws_id: int, body: FromRecordingIn, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    rec = db.get(Recording, body.recording_id)
    if rec is None:
        raise HTTPException(404, "That saved transcript was deleted.")
    it = WorkspaceItem(
        workspace_id=ws.id, kind="transcript", title=rec.title, text=rec.body, size=len(rec.body), status="ready", enabled=True,
        recording_id=rec.id, meta={"duration_seconds": rec.duration_seconds} if rec.duration_seconds else {},
    )
    db.add(it)
    _touch(ws)
    db.commit()
    return _item_out(it, len(svc.items_of(db, ws)), request)


@router.get("/{ws_id}/items/{item_id}", response_model=ItemFull)
def get_item(ws_id: int, item_id: int, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    it = _item(db, ws, item_id)
    n = next(i for i, x in enumerate(svc.items_of(db, ws), 1) if x.id == it.id)
    return _item_out(it, n, request, full=True)


@router.patch("/{ws_id}/items/{item_id}", response_model=ItemOut)
def update_item(ws_id: int, item_id: int, body: ItemPatch, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    it = _item(db, ws, item_id)
    if body.title is not None:
        it.title = body.title.strip() or it.title
    if body.enabled is not None:
        it.enabled = body.enabled
    if body.kind is not None:
        if it.kind == "image":
            raise HTTPException(422, "A picture stays a picture. Add the text it shows as a note instead.")
        it.kind = body.kind
    if body.text is not None:
        if it.status == "transcribing":
            raise HTTPException(409, "This recording is still being transcribed. Edit it when it's finished.")
        it.text = body.text
    _touch(ws)
    db.commit()
    n = next(i for i, x in enumerate(svc.items_of(db, ws), 1) if x.id == it.id)
    return _item_out(it, n, request)


@router.delete("/{ws_id}/items/{item_id}", status_code=204)
def delete_item(ws_id: int, item_id: int, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    it = _item(db, ws, item_id)
    up_id = it.upload_id
    db.delete(it)
    db.flush()
    if up_id and not db.scalar(select(GeneratedArticle.id).where(GeneratedArticle.image_url.like(f"%{up_id}%")).limit(1)):
        up = db.get(Upload, up_id)
        if up is not None:
            db.delete(up)
    _touch(ws)
    db.commit()


# ---- Long recordings: sent part by part ------------------------------------------------------------------


@router.post("/{ws_id}/items/media", response_model=ItemOut, status_code=201)
def start_media(ws_id: int, body: MediaIn, request: Request, db: Session = Depends(get_db)):
    """Start (or resume) a recording the browser sends in parts. The same file again resumes where it stopped."""
    ws = _get(db, ws_id)
    items = svc.items_of(db, ws)
    for n, it in enumerate(items, 1):
        m = it.meta or {}
        if it.kind == "transcript" and it.status == "transcribing" and it.filename == body.filename and m.get("file_size") == body.size:
            if m.get("parts_total") == body.parts_total:
                return _item_out(it, n, request)
    it = WorkspaceItem(
        workspace_id=ws.id, kind="transcript", title=_title_from(body.filename), filename=body.filename, size=body.size,
        text="", status="transcribing", enabled=True,
        meta={
            "file_size": body.size, "parts_total": body.parts_total, "parts_done": 0, "duration_seconds": body.duration_seconds,
            "speakers": body.speakers, "language": body.language, "transcribed_with": [],
        },
    )
    db.add(it)
    _touch(ws)
    db.commit()
    return _item_out(it, len(items) + 1, request)


@router.post("/{ws_id}/items/{item_id}/parts", response_model=ItemOut)
def add_part(ws_id: int, item_id: int, body: PartIn, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    it = _item(db, ws, item_id)
    meta = dict(it.meta or {})
    if it.status != "transcribing":
        raise HTTPException(409, "This recording is already finished.")
    expected = int(meta.get("parts_done") or 0) + 1
    if body.n != expected:
        raise HTTPException(409, f"Part {expected} comes next (got part {body.n}).")
    audio = _decode(body.data_base64, speech.MAX_AUDIO_BYTES, "audio part")
    corrections = rec_svc.load_corrections(db)
    names = [s["name"] for s in svc.confirmed_speakers(ws)]
    speaker_context = None
    if meta.get("speakers"):
        known = "; ".join(f"{s['label']} = {s['name']}" if s.get("label") else s["name"] for s in svc.confirmed_speakers(ws))
        tail = (it.text or "")[-900:]
        speaker_context = (
            "This clip is part of a longer recording."
            + (f" Speakers known so far: {known}." if known else "")
            + (f" Use the same labels as the previous clip, which ended with:\n{tail}" if tail else "")
        )
    try:
        mime = speech.audio_type(f"part-{body.n}.webm", body.mime_type)
        text, model = speech.transcribe(
            audio, f"part-{body.n}.{mime.rsplit('/', 1)[-1]}", mime, [*names, *rec_svc.vocabulary(corrections)], meta.get("language"),
            timed=True, offset_seconds=body.offset_seconds, speakers=bool(meta.get("speakers")), speaker_context=speaker_context,
        )
    except speech.BadAudio as e:
        raise HTTPException(422, str(e)) from e
    except speech.SpeechError as e:
        msg = str(e)
        if "rate limited" in msg.lower() or "429" in msg:
            raise HTTPException(
                429, "The free transcription limit is used up for now (about 8 hours of audio a day, 2 hours in any hour). "
                "Everything so far is saved: press Continue later, or tomorrow, to carry on.",
            ) from e
        raise HTTPException(503, msg) from e
    text, _ = rec_svc.apply_corrections(text, corrections)
    it.text = (it.text + "\n\n" + text.strip()).strip() if text.strip() else it.text
    meta["parts_done"] = body.n
    used = list(meta.get("transcribed_with") or [])
    if model not in used:
        used.append(model)
    meta["transcribed_with"] = used
    if meta.get("speakers") and not model.startswith("gemini"):
        # Only Gemini labels voices; when it was busy the part still came back (from Whisper), with times but no labels.
        missing = sorted({*(meta.get("unlabelled_parts") or []), body.n})
        meta["unlabelled_parts"] = missing
        which = "this recording" if int(meta.get("parts_total") or 1) == 1 else (
            f"part {missing[0]}" if len(missing) == 1 else f"{len(missing)} parts"
        )
        meta["warning"] = (
            f"No speaker labels in {which}: the AI that tells voices apart was busy, so the faster service "
            "transcribed it (with times, without names). Ask the chat who said what, or add it again later for labels."
        )
    if not meta.get("live") and body.n >= int(meta.get("parts_total") or 0):
        it.status = "ready"  # a live recording has no known length: it stays open until the editor ends it
    it.meta = meta
    _touch(ws)
    db.commit()
    n = next(i for i, x in enumerate(svc.items_of(db, ws), 1) if x.id == it.id)
    return _item_out(it, n, request)


@router.post("/{ws_id}/items/{item_id}/finish", response_model=ItemOut)
def finish_media(ws_id: int, item_id: int, body: FinishIn, request: Request, db: Session = Depends(get_db)):
    """Keep what was transcribed so far as a finished transcript (the editor stopped early)."""
    ws = _get(db, ws_id)
    it = _item(db, ws, item_id)
    if it.status == "transcribing":
        meta = dict(it.meta or {})
        if body.stopped:
            meta["warning"] = f"Stopped after part {meta.get('parts_done', 0)} of {meta.get('parts_total', '?')}: the rest wasn't transcribed."
        it.meta = meta
        it.status = "ready" if (it.text or "").strip() else "failed"
        _touch(ws)
        db.commit()
    n = next(i for i, x in enumerate(svc.items_of(db, ws), 1) if x.id == it.id)
    return _item_out(it, n, request)


# ---- Chat, speakers, quotes ------------------------------------------------------------------------------


@router.post("/{ws_id}/chat", response_model=list[MessageOut])
def chat(ws_id: int, body: ChatIn, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    try:
        asked, reply = svc.chat(db, ws, body.message)
    except svc.WorkspaceError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise _llm_error(e, "answer") from e
    return [_msg_out(asked), _msg_out(reply)]


@router.post("/{ws_id}/speakers/suggest")
def suggest_speakers(ws_id: int, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    try:
        rows, model = svc.suggest_speakers(db, ws)
    except svc.WorkspaceError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise _llm_error(e, "find the speakers") from e
    return {"speakers": rows, "model": model}


@router.put("/{ws_id}/speakers", response_model=list[Speaker])
def save_speakers(ws_id: int, body: SpeakersIn, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    ws.speakers = svc.clean_speakers([s.model_dump() for s in body.speakers])
    _touch(ws)
    db.commit()
    return ws.speakers


@router.post("/{ws_id}/speakers/apply")
def apply_speakers(ws_id: int, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    try:
        changed = svc.apply_speaker_names(db, ws)
    except svc.WorkspaceError as e:
        raise HTTPException(422, str(e)) from e
    return {"changed": changed}


@router.post("/{ws_id}/quotes", response_model=MessageOut)
def quotes(ws_id: int, body: QuotesIn, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    try:
        return _msg_out(svc.pull_quotes(db, ws, body.focus))
    except svc.WorkspaceError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise _llm_error(e, "pull quotes") from e


# ---- Articles --------------------------------------------------------------------------------------------


@router.post("/{ws_id}/articles", response_model=DraftOut, status_code=202)
def write_article(ws_id: int, body: ArticleIn, request: Request, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    try:
        svc.article_sections(db, ws)  # fail now, not in the background, when there's nothing or too much
    except svc.WorkspaceError as e:
        raise HTTPException(422, str(e)) from e
    job = draft_jobs.create_for_workspace(
        db, ws.id, ws.title, {"note": body.note, "tone": body.tone, "base_url": _public_base(request)}
    )
    return {
        "job_id": job.id, "status": job.status, "step": job.step, "error": job.error, "article_id": None, "headline": None,
        "article_status": None, "created_at": job.created_at,
    }


@router.post("/{ws_id}/drafts/{article_id}/revise", response_model=MessageOut)
def revise(ws_id: int, article_id: int, body: ReviseIn, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    article = db.get(GeneratedArticle, article_id)
    if article is None:
        raise HTTPException(404, "That story was deleted.")
    try:
        return _msg_out(svc.revise_draft(db, ws, article, body.instruction))
    except svc.WorkspaceError as e:
        raise HTTPException(409, str(e)) from e
    except LLMError as e:
        raise _llm_error(e, "make that change") from e


@router.post("/{ws_id}/messages/{msg_id}/restore")
def restore(ws_id: int, msg_id: int, db: Session = Depends(get_db)):
    ws = _get(db, ws_id)
    msg = db.get(WorkspaceMessage, msg_id)
    if msg is None or msg.workspace_id != ws.id:
        raise HTTPException(404, "That message was deleted.")
    try:
        article = svc.restore_revision(db, ws, msg)
    except svc.WorkspaceError as e:
        raise HTTPException(409, str(e)) from e
    return {"article_id": article.id}


@router.delete("/{ws_id}/messages", status_code=204)
def clear_chat(ws_id: int, db: Session = Depends(get_db)):
    """Start the conversation over. Materials, speakers and drafts stay."""
    ws = _get(db, ws_id)
    for m in svc.messages_of(db, ws):
        db.delete(m)
    _touch(ws)
    db.commit()
