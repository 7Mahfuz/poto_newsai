from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import RawArticle, StoryCluster
from app.schemas import ArticleDetail, ClusterOut, RawArticleDetail, RawArticleOut
from app.services.llm.router import LLMError
from app.services.writer import generate_for_cluster

router = APIRouter(prefix="/api", tags=["stories"], dependencies=[Depends(require_admin)])


def _cluster_out(c: StoryCluster) -> ClusterOut:
    out = ClusterOut.model_validate(c, from_attributes=True)
    arts = sorted(c.articles, key=lambda a: a.fetched_at, reverse=True)
    out.articles = [RawArticleOut.model_validate(a) for a in arts]
    out.article_count = len(arts)
    out.outlets = sorted({a.source.name for a in arts})
    out.generated_id = c.generated[0].id if c.generated else None
    return out


@router.get("/stories", response_model=list[ClusterOut])
def list_stories(
    hours: int = Query(72, ge=1, le=24 * 14),
    status: str | None = None,
    min_outlets: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    stmt = (
        select(StoryCluster)
        .where(StoryCluster.first_seen >= since)
        .options(
            selectinload(StoryCluster.articles).selectinload(RawArticle.source),
            selectinload(StoryCluster.generated),
        )
        .order_by(StoryCluster.updated_at.desc())
        .limit(300)
    )
    if status:
        stmt = stmt.where(StoryCluster.status == status)
    out = [_cluster_out(c) for c in db.scalars(stmt)]
    out = [c for c in out if len(c.outlets) >= min_outlets]
    out.sort(key=lambda c: (len(c.outlets), c.updated_at), reverse=True)
    return out


@router.post("/stories/{cluster_id}/generate", response_model=ArticleDetail)
def generate_story(cluster_id: int, db: Session = Depends(get_db)):
    c = db.get(StoryCluster, cluster_id)
    if not c:
        raise HTTPException(404, "Story not found")
    if c.generated:
        raise HTTPException(409, "This story already has a draft")
    try:
        gen = generate_for_cluster(db, c)
    except LLMError as e:
        db.rollback()
        c = db.get(StoryCluster, cluster_id)
        c.last_error = f"LLMError: {e}"[:1000]  # shown on Stories next to the story
        db.commit()
        raise HTTPException(503, str(e)) from e
    c.last_error = None
    db.commit()
    return gen


@router.post("/stories/{cluster_id}/ignore", response_model=ClusterOut)
def ignore_story(cluster_id: int, db: Session = Depends(get_db)):
    c = db.get(StoryCluster, cluster_id)
    if not c:
        raise HTTPException(404, "Story not found")
    c.status = "ignored" if c.status != "ignored" else "collecting"
    db.commit()
    return _cluster_out(c)


@router.get("/raw/{raw_id}", response_model=RawArticleDetail)
def get_raw(raw_id: int, db: Session = Depends(get_db)):
    a = db.get(RawArticle, raw_id)
    if not a:
        raise HTTPException(404, "Article not found")
    return a
