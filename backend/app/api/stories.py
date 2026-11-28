from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import RawArticle, StoryCluster
from app.schemas import (
    ArticleDetail,
    ClusterOut,
    ComposeIn,
    ComposePickedIn,
    ComposePickedOut,
    RawArticleDetail,
    RawArticleOut,
    SkippedPick,
)
from app.services.picked import Pick, store_picks
from app.services.llm.router import LLMError
from app.services.writer import MAX_COMPOSE_SOURCES, generate_for_cluster, generate_from_sources, style_note_for

router = APIRouter(prefix="/api", tags=["stories"], dependencies=[Depends(require_admin)])


def _cluster_out(c: StoryCluster) -> ClusterOut:
    out = ClusterOut.model_validate(c, from_attributes=True)
    arts = sorted(c.articles, key=lambda a: a.fetched_at, reverse=True)
    out.articles = [RawArticleOut.model_validate(a).model_copy(update={"has_text": bool(a.text)}) for a in arts]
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


@router.post("/stories/compose", response_model=ArticleDetail, status_code=201)
def compose_story(body: ComposeIn, db: Session = Depends(get_db)):
    """Write one new draft from articles the editor picked, even across different stories."""
    ids = list(dict.fromkeys(body.raw_article_ids))  # de-duplicate, keep the editor's order
    if len(ids) > MAX_COMPOSE_SOURCES:
        raise HTTPException(422, f"Pick at most {MAX_COMPOSE_SOURCES} articles to build one draft from.")
    found = {
        a.id: a
        for a in db.scalars(
            select(RawArticle).where(RawArticle.id.in_(ids)).options(selectinload(RawArticle.source))
        )
    }
    missing = [i for i in ids if i not in found]
    if missing:
        raise HTTPException(404, "Some chosen articles no longer exist. Refresh the page and pick again.")
    sources = [found[i] for i in ids]
    no_text = [a for a in sources if not a.text]
    if no_text:
        names = "; ".join(f"{a.source.name}: {a.title[:80]}" for a in no_text[:3])
        raise HTTPException(
            422, f"The full text of these articles hasn't been extracted yet, so the AI can't use them: {names}"
        )
    try:
        gen = generate_from_sources(db, sources, style_note=style_note_for(body.tone, body.note))
    except LLMError as e:
        db.rollback()
        raise HTTPException(503, str(e)) from e
    return gen


@router.post("/stories/compose-picked", response_model=ComposePickedOut, status_code=201)
def compose_picked(body: ComposePickedIn, db: Session = Depends(get_db)):
    """Read the picked pages in full, store them, and write one new draft from the readable ones."""
    picks = [
        Pick(
            url=str(i.url), title=i.title, outlet=i.outlet, feed_url=i.feed_url, category=i.category,
            summary=i.summary, published_at=i.published_at, image_url=i.image_url,
        )
        for i in body.items
    ]
    picks = list({p.url: p for p in picks}.values())  # same article picked twice
    sources, skipped = store_picks(db, picks)
    skipped_out = [SkippedPick(url=s.url, title=s.title, reason=s.reason) for s in skipped]
    if not sources:
        db.rollback()
        detail = "; ".join(f"{s.title[:70]}: {s.reason}" for s in skipped[:4])
        raise HTTPException(422, f"None of the picked articles could be read in full, so there is nothing to write from. {detail}")
    db.commit()  # keep the stored articles even if the AI step fails, so a retry doesn't re-download them
    try:
        gen = generate_from_sources(db, sources, style_note=style_note_for(body.tone, body.note))
    except LLMError as e:
        db.rollback()
        raise HTTPException(503, f"The articles were read, but the AI couldn't write the draft: {e}") from e
    return ComposePickedOut(article_id=gen.id, headline=gen.headline, used=len(sources), skipped=skipped_out)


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
