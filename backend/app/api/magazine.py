"""Magazine setup: browse Potomac24's published stories with filters, then export the picked ones as a
magazine issue (HTML, PDF or Word). Nothing is stored: each export is built from the live site (an uploaded
cover image lives with the other uploads)."""

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.transcripts import _public_base
from app.auth import require_admin
from app.db import get_db
from app.models import Upload
from app.services import daily_desk, image_edit
from app.services import magazine as svc
from app.services import magazine_covers as covers
from app.services.llm.router import LLMError

router = APIRouter(prefix="/api/magazine", tags=["magazine"], dependencies=[Depends(require_admin)])

MEDIA = {
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _ids(raw: str, what: str) -> list[int]:
    try:
        ids = [int(x) for x in raw.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(422, f"{what} must be a comma-separated list of numbers") from None
    if len(ids) > 50:
        raise HTTPException(422, f"Too many {what} (50 at most)")
    return ids


def _issue(body: svc.MagazineOptions, request: Request, db: Session) -> svc.Issue:
    """Build the issue from the live site, with the uploaded cover image attached when one is chosen."""
    try:
        issue = svc.build_issue(body)
    except svc.WPError as e:
        raise HTTPException(502, str(e)) from e
    if not issue.articles:
        raise HTTPException(404, "None of the picked stories could be found on Potomac24 (they may have been unpublished)")
    if body.cover_upload_id:
        up = db.get(Upload, body.cover_upload_id)
        if up is None:
            raise HTTPException(422, "The uploaded cover image is no longer on the server. Upload it again.")
        issue.attach_upload(f"{_public_base(request)}/api/uploads/{up.id}", up.data)
    elif body.cover_style == "upload":
        raise HTTPException(422, "Upload a cover image first, or pick one of the cover designs.")
    return issue


@router.get("/taxonomy")
def get_taxonomy():
    try:
        return svc.taxonomy()
    except svc.WPError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/posts")
def list_posts(
    after: date | None = None,
    before: date | None = None,
    categories: str = "",
    tags: str = "",
    q: str = Query("", max_length=120),
    page: int = Query(1, ge=1, le=500),
    per_page: int = Query(24, ge=1, le=100),
):
    if after and before and after > before:
        raise HTTPException(422, "The start date is after the end date")
    try:
        return svc.search_posts(
            after=after,
            before=before,
            categories=_ids(categories, "categories"),
            tags=_ids(tags, "tags"),
            q=q,
            page=page,
            per_page=per_page,
        )
    except svc.WPError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/export")
def export(
    body: svc.MagazineOptions,
    request: Request,
    format: Literal["html", "pdf", "docx"] = "html",
    download: bool = False,
    db: Session = Depends(get_db),
):
    issue = _issue(body, request, db)
    headers = {"X-Missing-Posts": ",".join(map(str, issue.missing))} if issue.missing else {}
    if format == "html":
        content: bytes | str = svc.render_html(issue)
    elif format == "pdf":
        try:
            content = svc.render_pdf(issue)
        except svc.PdfEngineMissing as e:
            raise HTTPException(503, str(e)) from e
    else:
        from app.services.magazine_docx import render_docx

        content = render_docx(issue)
    if download or format != "html":
        headers["Content-Disposition"] = f'attachment; filename="{svc.file_stem(issue)}.{format}"'
    return Response(content, media_type=MEDIA[format], headers=headers)


@router.post("/covers")
def cover_gallery(body: svc.MagazineOptions, request: Request, db: Session = Depends(get_db)):
    """Every cover design filled with this issue's title, photos and headlines: thumbnails for the picker, plus
    each design's HTML template (to copy and edit) and the list of placeholders a template can use."""
    issue = _issue(body, request, db)
    designs = [
        {
            "id": d.id,
            "name": d.name,
            "description": d.description,
            "html": svc.render_cover_page(issue, style=d.id),
            "source": d.source,
        }
        for d in covers.DESIGNS.values()
    ]
    custom = None
    if body.cover_html.strip():
        try:
            covers.sanitize(body.cover_html)
            custom = svc.render_cover_page(issue, style="custom")
        except covers.CoverHtmlError:
            custom = None
    return {
        "designs": designs,
        "custom": custom,
        "upload": svc.render_cover_page(issue, style="upload") if issue.cover_upload_url else None,
        "placeholders": covers.PLACEHOLDERS,
    }


class CoverHtmlIn(BaseModel):
    html: str = Field(max_length=200_000)


@router.post("/cover/clean")
def clean_cover_html(body: CoverHtmlIn):
    """An uploaded or typed cover template with scripts, frames and event handlers removed."""
    try:
        return {"html": covers.sanitize(body.html)}
    except covers.CoverHtmlError as e:
        raise HTTPException(422, str(e)) from e


class CoverPhotoIn(BaseModel):
    options: svc.MagazineOptions
    description: str = Field("", max_length=600)
    image_text: str | None = Field(None, max_length=60)  # words to letter onto the picture; empty: no text


@router.post("/cover/photo-ai")
def cover_photo_ai(body: CoverPhotoIn, request: Request, db: Session = Depends(get_db)):
    """Make a new cover photo with AI (portrait, up to a minute). Empty description: the AI pictures the issue's
    theme from its title and lead stories. Stored with the uploads; the editor uses it like an uploaded photo."""
    if not image_edit.available():
        raise HTTPException(
            503,
            "AI pictures aren't set up on the server. Add the free Cloudflare Workers AI account "
            "(CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN), or upload a photo instead.",
        )
    description = body.description.strip()
    if not description:
        description = covers.photo_description(_issue(body.options.model_copy(update={"cover_upload_id": None}), request, db))
    try:
        data, ctype = daily_desk._compact(*image_edit.generate(description, shape="portrait", text=body.image_text))
    except image_edit.ImageEditError as e:
        raise HTTPException(502, str(e)) from e
    up = Upload(id=uuid.uuid4().hex, filename="ai-cover.jpg" if ctype == "image/jpeg" else "ai-cover.png",
                content_type=ctype, size=len(data), data=data)
    db.add(up)
    db.commit()
    return {"id": up.id, "url": f"{_public_base(request)}/api/uploads/{up.id}", "description": description}


class CoverAIIn(BaseModel):
    options: svc.MagazineOptions
    instruction: str = Field(min_length=3, max_length=1500)


@router.post("/cover/ai")
def cover_ai(body: CoverAIIn, request: Request, db: Session = Depends(get_db)):
    """Describe a change in plain words; the AI returns a new cover template (and any new title, subtitle, label
    or colour). Nothing is saved: the editor sees it in the preview and can undo it."""
    issue = _issue(body.options, request, db)
    try:
        result = covers.redesign(issue, body.instruction)
    except covers.CoverHtmlError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(
            503, "The AI couldn't redesign the cover right now (no AI provider answered). Try again in a minute."
        ) from e
    return result
