from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import GeneratedArticle, RawArticle, StoryCluster
from app.schemas import (
    ArticleCard,
    ArticleDetail,
    ArticlePatch,
    HeadlineIdeasOut,
    ImageSearchIn,
    PolishIn,
    PolishOut,
    RegenerateIn,
    ReviewIn,
)
from app.services.categories import CATEGORIES
from app.services.llm.router import LLMError
from app.services import editorial, images, pdf_export, radar, social
from app.services.opportunity_story import is_card_source, regenerate_note, regenerate_prompt
from app.services.writer import (
    fact_check,
    generate_for_cluster,
    generate_from_sources,
    headline_options,
    polish_body,
    slugify,
    style_note_for,
)

router = APIRouter(prefix="/api/articles", tags=["articles"], dependencies=[Depends(require_admin)])

def _card(a: GeneratedArticle) -> ArticleCard:
    card = ArticleCard.model_validate(a)
    names = sorted({s.source.name for s in a.sources})
    card.source_names, card.source_count = names, len(a.sources)
    card.fact_verdict = (a.fact_check or {}).get("verdict")
    return card


@router.get("", response_model=dict)
def list_articles(
    status: str | None = None,
    q: str | None = None,
    category: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(24, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(GeneratedArticle).options(
        selectinload(GeneratedArticle.sources).selectinload(RawArticle.source)
    )
    count_stmt = select(func.count(GeneratedArticle.id))
    filters = []
    if status:
        filters.append(GeneratedArticle.status == status)
    if q:
        like = f"%{q}%"
        filters.append(or_(GeneratedArticle.headline.ilike(like), GeneratedArticle.summary.ilike(like)))
    # Topic counts respect the status/search filters but not the topic filter itself.
    cat_stmt = select(GeneratedArticle.category, func.count()).group_by(GeneratedArticle.category)
    for f in filters:
        cat_stmt = cat_stmt.where(f)
    if category:
        filters.append(GeneratedArticle.category == category)
    for f in filters:
        stmt, count_stmt = stmt.where(f), count_stmt.where(f)
    total = db.scalar(count_stmt) or 0
    rows = db.scalars(stmt.order_by(GeneratedArticle.created_at.desc()).offset((page - 1) * size).limit(size)).all()
    counts = dict(db.execute(select(GeneratedArticle.status, func.count()).group_by(GeneratedArticle.status)).all())
    return {
        "items": [_card(a) for a in rows],
        "total": total,
        "page": page,
        "size": size,
        "counts": counts,
        "category_counts": dict(db.execute(cat_stmt).all()),
    }


@router.get("/categories", response_model=list[str])
def list_categories():
    return CATEGORIES


def _get(db: Session, article_id: int) -> GeneratedArticle:
    a = db.scalar(
        select(GeneratedArticle)
        .where(GeneratedArticle.id == article_id)
        .options(selectinload(GeneratedArticle.sources).selectinload(RawArticle.source))
    )
    if not a:
        raise HTTPException(404, "Article not found")
    return a


@router.get("/{article_id}", response_model=ArticleDetail)
def get_article(article_id: int, db: Session = Depends(get_db)):
    return _get(db, article_id)


@router.patch("/{article_id}", response_model=ArticleDetail)
def update_article(article_id: int, body: ArticlePatch, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    data = body.model_dump(exclude_unset=True)
    if "category" in data:
        if data["category"] not in CATEGORIES:
            raise HTTPException(422, f"Unknown topic. Use one of: {', '.join(CATEGORIES)}")
    body_changed = "body_md" in data and data["body_md"] != a.body_md
    for k, v in data.items():
        setattr(a, k, v)
    if "headline" in data:
        a.slug = slugify(a.headline)
    if body_changed:
        # The automatic checks described the old text: re-score wording now (no LLM), and mark the
        # fact check as stale until the editor re-runs it.
        editorial.recheck_originality(a)
        editorial.mark_fact_check_stale(a)
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/review", response_model=ArticleDetail)
def review_article(
    article_id: int, body: ReviewIn, db: Session = Depends(get_db), editor: str = Depends(require_admin)
):
    a = _get(db, article_id)
    if body.action == "publish" and a.status != "approved":
        raise HTTPException(409, "Approve this draft before marking it as published.")
    if body.action in ("approve", "publish"):
        risks = editorial.review_risks(a)
        if risks and not body.override:
            raise HTTPException(
                409, "This draft has unresolved check warnings (" + ", ".join(risks) + "). Confirm to override."
            )
        if risks:
            editorial.record_override(a, body.action, risks, editor)
    a.status = {"approve": "approved", "reject": "rejected", "publish": "published", "reopen": "draft"}[body.action]
    a.reviewed_at = None if body.action == "reopen" else datetime.now(timezone.utc)
    if body.notes is not None:
        a.reviewer_notes = body.notes
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/regenerate", response_model=ArticleDetail)
def regenerate_article(article_id: int, body: RegenerateIn, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before rewriting it.")
    cluster = db.get(StoryCluster, a.cluster_id) if a.cluster_id else None
    note = style_note_for(body.tone, body.note)
    try:
        if cluster is not None:
            generate_for_cluster(db, cluster, style_note=note, existing=a)
        else:
            # Built from hand-picked articles (or its story was deleted): rewrite from the same sources.
            sources = list(a.sources)
            if not sources:
                raise HTTPException(409, "The source articles for this draft no longer exist, so it can't be rewritten.")
            extra = {}
            if all(is_card_source(s.url) for s in sources):
                # Written from Funding / Pitch competition / Event cards: same writer, and the card pictures again.
                photos = [c for c in a.image_candidates or [] if c.get("provider") in ("upload", "listing")]
                extra = {"writer_prompt": regenerate_prompt(db, sources), "provided_images": photos}
                note = regenerate_note(db, sources, note)
            elif all(s.url.startswith(radar.INTERNAL_SOURCE_URL + "/") for s in sources):
                # Written from Scoop Radar records (SEC filings, federal awards): the scoop writer's rules again.
                extra = {"writer_prompt": "scoop_writer"}
                note = radar.roundup_note(len(sources), note)
            elif all(s.status == "manual" for s in sources):
                # Written from a submitted transcript: keep its writer prompt and the editor's own photos.
                photos = [c for c in a.image_candidates or [] if c.get("provider") == "upload"]
                extra = {"writer_prompt": "transcript_writer", "provided_images": photos}
            generate_from_sources(db, sources, style_note=note, existing=a, **extra)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e
    return _get(db, article_id)


@router.post("/{article_id}/recheck", response_model=ArticleDetail)
def recheck_article(article_id: int, db: Session = Depends(get_db)):
    """Re-run the wording check and the AI fact check on the current text (e.g. after manual edits)."""
    a = _get(db, article_id)
    editorial.recheck_originality(a)
    a.fact_check = {**fact_check(db, a.body_md, list(a.sources)), "overrides": (a.fact_check or {}).get("overrides") or []}
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/headlines", response_model=HeadlineIdeasOut)
def suggest_headlines(article_id: int, db: Session = Depends(get_db)):
    """Five alternative headlines for the current text. Nothing is saved until the editor picks one."""
    a = _get(db, article_id)
    try:
        return {"options": headline_options(db, a)}
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.post("/{article_id}/polish", response_model=PolishOut)
def polish_article(article_id: int, body: PolishIn, db: Session = Depends(get_db)):
    """A suggested edit of the body (shorter, simpler, …). Returned for preview; saving is a normal PATCH."""
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before editing it.")
    try:
        return polish_body(db, body.body_md or a.body_md, body.action, body.note)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.post("/{article_id}/images/search", response_model=ArticleDetail)
def search_images(article_id: int, body: ImageSearchIn, db: Session = Depends(get_db)):
    """Search the free image libraries with the editor's own words and add the results to the picker."""
    a = _get(db, article_id)
    found = images.find_candidates([body.query], [])
    if not found:
        raise HTTPException(
            404,
            f'No free images found for "{body.query}". Try simpler words (a place, an object or a setting).'
            if images.any_provider() else
            "No image library is connected. Set PEXELS_API_KEY, UNSPLASH_ACCESS_KEY or BOT_CONTACT on the server.",
        )
    existing = a.image_candidates or []
    known = {c["url"] for c in existing}
    a.image_candidates = [c for c in found if c["url"] not in known] + existing
    db.commit()
    return _get(db, article_id)


# ---- One-click social pack ----------------------------------------------------------------------------------


class SocialIn(BaseModel):
    note: str | None = Field(None, max_length=500)


class SocialCard(BaseModel):
    kind: str = "fact"
    title: str = ""
    text: str = ""
    big: str = ""
    credit: str = ""


class SocialNewsletter(BaseModel):
    headline: str = ""
    blurb: str = ""


class SocialPatch(BaseModel):
    linkedin: str | None = Field(None, max_length=3000)
    x_thread: list[str] | None = Field(None, max_length=6)
    newsletter: SocialNewsletter | None = None
    instagram_caption: str | None = Field(None, max_length=2200)
    cards: list[SocialCard] | None = Field(None, max_length=6)


@router.get("/{article_id}/social")
def get_social(article_id: int, db: Session = Depends(get_db)):
    """The article's social pack, or null when none was made yet."""
    return _get(db, article_id).social_pack


@router.post("/{article_id}/social")
def make_social(article_id: int, body: SocialIn, db: Session = Depends(get_db)):
    """Write (or rewrite) the social pack from the article as it is now."""
    a = _get(db, article_id)
    if not (a.body_md or "").strip():
        raise HTTPException(409, "The article has no text yet, so there's nothing to post about.")
    try:
        return social.build(db, a, body.note)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.patch("/{article_id}/social")
def edit_social(article_id: int, body: SocialPatch, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    try:
        return social.save_edits(db, a, body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.delete("/{article_id}", status_code=204)
def delete_article(article_id: int, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    db.delete(a)
    db.commit()


@router.get("/{article_id}/export", response_class=PlainTextResponse)
def export_article(article_id: int, format: str = "md", db: Session = Depends(get_db)):
    a = _get(db, article_id)
    credits = ", ".join(sorted({s.source.name for s in a.sources}))
    if format == "json":
        return PlainTextResponse(ArticleDetail.model_validate(a).model_dump_json(indent=2), media_type="application/json")
    if format == "pdf":
        name = f"{a.slug or 'article'}-{a.id}.pdf"[:120]
        return Response(
            pdf_export.article_pdf(a),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    lines = [f"# {a.headline}", ""]
    if a.dek:
        lines += [f"*{a.dek}*", ""]
    if a.image_url:
        lines += [f"![{a.headline}]({a.image_url})", f"<small>{a.image_credit or ''}</small>", ""]
    lines += [a.body_md, "", "---", f"Based on reporting from {credits}."]
    for s in a.sources:
        lines.append(f"- [{s.source.name}: {s.title}]({s.url})")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")
