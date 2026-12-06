"""Magazine setup: browse Potomac24's published stories with filters, then export the picked ones as a
magazine issue (HTML, PDF or Word). Nothing is stored: each export is built from the live site."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.auth import require_admin
from app.services import magazine as svc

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
def export(body: svc.MagazineOptions, format: Literal["html", "pdf", "docx"] = "html", download: bool = False):
    try:
        issue = svc.build_issue(body)
    except svc.WPError as e:
        raise HTTPException(502, str(e)) from e
    if not issue.articles:
        raise HTTPException(404, "None of the picked stories could be found on Potomac24 (they may have been unpublished)")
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
