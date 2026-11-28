from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import DraftJob, RawArticle, StoryCluster
from app.schemas import (
    ArticleDetail,
    ClusterOut,
    ComposeIn,
    ComposePickedIn,
    DraftJobOut,
    RawArticleDetail,
    RawArticleOut,

)
from app.services import draft_jobs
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


def _job_out(job: DraftJob) -> DraftJobOut:
    return DraftJobOut.model_validate(job).model_copy(update={"picked": len(job.request.get("items", []))})


@router.post("/stories/compose-picked", response_model=DraftJobOut, status_code=202)
def compose_picked(body: ComposePickedIn, db: Session = Depends(get_db)):
    """Start writing one draft from articles picked in a scan. Returns at once; the job runs in the
    background and GET /api/draft-jobs shows its progress."""
    items = list({str(i.url): i.model_dump(mode="json") for i in body.items}.values())  # same article picked twice
    job = draft_jobs.create(db, {"items": items, "tone": body.tone, "note": body.note})
    return _job_out(job)


@router.get("/draft-jobs", response_model=list[DraftJobOut])
def list_draft_jobs(db: Session = Depends(get_db)):
    """Stories being written, plus ones that finished in the last day and weren't cleared."""
    draft_jobs.mark_stale(db)
    since = datetime.now(timezone.utc) - timedelta(days=1)
    jobs = db.scalars(
        select(DraftJob)
        .where(DraftJob.dismissed.is_(False), DraftJob.created_at >= since)
        .order_by(DraftJob.id.desc())
        .limit(50)
    )
    return [_job_out(j) for j in jobs]


def _get_job(db: Session, job_id: int) -> DraftJob:
    job = db.get(DraftJob, job_id)
    if job is None:
        raise HTTPException(404, "That writing job no longer exists")
    return job


@router.post("/draft-jobs/{job_id}/retry", response_model=DraftJobOut, status_code=202)
def retry_draft_job(job_id: int, db: Session = Depends(get_db)):
    old = _get_job(db, job_id)
    if old.status != "failed":
        raise HTTPException(409, "Only a failed job can be tried again")
    old.dismissed = True
    return _job_out(draft_jobs.create(db, old.request))


@router.post("/draft-jobs/{job_id}/dismiss", status_code=204)
def dismiss_draft_job(job_id: int, db: Session = Depends(get_db)):
    job = _get_job(db, job_id)
    if job.status in ("queued", "running"):
        raise HTTPException(409, "This story is still being written; it can be cleared once it finishes")
    job.dismissed = True
    db.commit()


@router.post("/draft-jobs/clear-finished", status_code=204)
def clear_finished_draft_jobs(db: Session = Depends(get_db)):
    for job in db.scalars(select(DraftJob).where(DraftJob.status.in_(["done", "failed"]), DraftJob.dismissed.is_(False))):
        job.dismissed = True
    db.commit()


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
