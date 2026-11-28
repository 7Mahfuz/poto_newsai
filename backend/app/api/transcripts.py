"""Write a news draft from a meeting or program transcript, with optional photos and instructions."""

import base64
import binascii
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db
from app.models import Upload
from app.schemas import ArticleDetail
from app.services.llm.router import LLMError
from app.services.transcript import MAX_TRANSCRIPT_CHARS, EventDetails, TranscriptError, docx_text, draft_from_transcript
from app.services.writer import TONE_NOTES, style_note_for

router = APIRouter(prefix="/api", tags=["transcripts"], dependencies=[Depends(require_admin)])
# Uploaded photos must load inside published posts and <img> tags, which send no admin token.
public = APIRouter(prefix="/api", tags=["uploads"])

MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_IMAGES = 5
MAX_DOCX_BYTES = 15 * 1024 * 1024
_IMAGE_MAGIC = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
}


def _decode(data_base64: str, limit: int, what: str) -> bytes:
    if len(data_base64) > limit * 4 // 3 + 16:
        raise HTTPException(413, f"That {what} is too large (limit {limit // (1024 * 1024)} MB).")
    try:
        return base64.b64decode(data_base64.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, f"The {what} could not be read. Try choosing it again.") from e


def _image_type(data: bytes) -> str | None:
    for magic, ctype in _IMAGE_MAGIC.items():
        if data.startswith(magic):
            return ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _public_base(request: Request) -> str:
    configured = get_settings().public_api_url.rstrip("/")
    if configured:
        return configured
    # Behind Render's proxy the app sees plain http; the proxy says what the browser actually used.
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


class UploadIn(BaseModel):
    filename: str = Field(max_length=300)
    data_base64: str


class UploadOut(BaseModel):
    id: str
    url: str
    content_type: str
    size: int


@router.post("/uploads", response_model=UploadOut, status_code=201)
def upload_image(body: UploadIn, request: Request, db: Session = Depends(get_db)):
    data = _decode(body.data_base64, MAX_IMAGE_BYTES, "image")
    ctype = _image_type(data)
    if ctype is None:
        raise HTTPException(415, "Only JPEG, PNG, WebP or GIF images can be attached.")
    up = Upload(id=uuid.uuid4().hex, filename=body.filename.strip() or "photo", content_type=ctype, size=len(data), data=data)
    db.add(up)
    db.commit()
    return UploadOut(id=up.id, url=f"{_public_base(request)}/api/uploads/{up.id}", content_type=ctype, size=up.size)


@public.get("/uploads/{upload_id}")
def get_upload(upload_id: str, db: Session = Depends(get_db)):
    up = db.get(Upload, upload_id) if len(upload_id) == 32 else None
    if up is None:
        raise HTTPException(404, "Image not found")
    return Response(
        content=up.data,
        media_type=up.content_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )


class FileIn(BaseModel):
    filename: str = Field(max_length=300)
    data_base64: str


@router.post("/transcripts/text")
def transcript_text(body: FileIn):
    """Plain text of an uploaded Word transcript (.txt/.vtt/.srt are read in the browser)."""
    if not body.filename.lower().endswith(".docx"):
        raise HTTPException(415, "Only .docx files are read here; paste the text or use a .txt, .vtt or .srt file.")
    try:
        text = docx_text(_decode(body.data_base64, MAX_DOCX_BYTES, "file"))
    except TranscriptError as e:
        raise HTTPException(422, str(e)) from e
    if not text:
        raise HTTPException(422, "That Word document has no text in it.")
    return {"text": text}


class PhotoIn(BaseModel):
    upload_id: str = Field(min_length=32, max_length=32)
    caption: str | None = Field(None, max_length=300)
    credit: str | None = Field(None, max_length=200)


class TranscriptDraftIn(BaseModel):
    transcript: str = Field(min_length=1, max_length=MAX_TRANSCRIPT_CHARS * 2)  # cleaned length is checked later
    title: str | None = Field(None, max_length=200)
    organization: str | None = Field(None, max_length=200)
    event_date: date | None = None
    location: str | None = Field(None, max_length=200)
    instructions: str | None = Field(None, max_length=1500)
    tone: str = Field("neutral", pattern="^(" + "|".join(TONE_NOTES) + ")$")
    photos: list[PhotoIn] = Field(default_factory=list, max_length=MAX_IMAGES)


@router.post("/transcripts/draft", response_model=ArticleDetail, status_code=201)
def draft(body: TranscriptDraftIn, request: Request, db: Session = Depends(get_db)):
    base = _public_base(request)
    provided = []
    for p in body.photos:
        up = db.get(Upload, p.upload_id)
        if up is None:
            raise HTTPException(404, "One of the attached photos is missing. Remove it and attach it again.")
        url = f"{base}/api/uploads/{up.id}"
        provided.append({
            "url": url,
            "thumb": url,
            "credit": (p.credit or "").strip() or "Photo provided to Potomac24",
            "caption": (p.caption or "").strip() or None,
            "link": url,
            "provider": "upload",
            "license": "Provided by the submitter",
            "safe": True,
        })
    event = EventDetails(
        title=(body.title or "").strip() or None,
        organization=(body.organization or "").strip() or None,
        event_date=body.event_date,
        location=(body.location or "").strip() or None,
    )
    try:
        return draft_from_transcript(
            db, body.transcript, event=event, style_note=style_note_for(body.tone, body.instructions), provided_images=provided
        )
    except TranscriptError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(503, f"The AI couldn't write the draft: {e}") from e
