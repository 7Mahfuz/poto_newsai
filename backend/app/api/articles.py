from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import GeneratedArticle, RawArticle, StoryCluster
from app.schemas import ArticleCard, ArticleDetail, ArticlePatch, RegenerateIn, ReviewIn
from app.services.categories import CATEGORIES
from app.services.llm.router import LLMError
from app.services.writer import generate_for_cluster, slugify

router = APIRouter(prefix="/api/articles", tags=["articles"], dependencies=[Depends(require_admin)])

TONE_NOTES = {
    "neutral": None,
    "explanatory": "Explain the background and why it matters; add a short 'What it means' section.",
    "brief": "Keep it tight: 250-350 words.",
    "detailed": "Go deeper: 600-800 words with subheads.",
}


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
    for k, v in data.items():
        setattr(a, k, v)
    if "headline" in data:
        a.slug = slugify(a.headline)
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/review", response_model=ArticleDetail)
def review_article(article_id: int, body: ReviewIn, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    a.status = {"approve": "approved", "reject": "rejected", "publish": "published", "reopen": "draft"}[body.action]
    a.reviewed_at = None if body.action == "reopen" else datetime.now(timezone.utc)
    if body.notes is not None:
        a.reviewer_notes = body.notes
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/regenerate", response_model=ArticleDetail)
def regenerate_article(article_id: int, body: RegenerateIn, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    cluster = db.get(StoryCluster, a.cluster_id) if a.cluster_id else None
    if cluster is None:
        raise HTTPException(409, "The story cluster for this article no longer exists")
    note = " ".join(n for n in (TONE_NOTES[body.tone], body.note) if n) or None
    try:
        generate_for_cluster(db, cluster, style_note=note, existing=a)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e
    return _get(db, article_id)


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
    lines = [f"# {a.headline}", ""]
    if a.dek:
        lines += [f"*{a.dek}*", ""]
    if a.image_url:
        lines += [f"![{a.headline}]({a.image_url})", f"<small>{a.image_credit or ''}</small>", ""]
    lines += [a.body_md, "", "---", f"Based on reporting from {credits}."]
    for s in a.sources:
        lines.append(f"- [{s.source.name}: {s.title}]({s.url})")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")
