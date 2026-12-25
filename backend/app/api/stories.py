from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.db import get_db
from app.models import DeskItem, DraftJob, GeneratedArticle, RawArticle, StoryCluster, as_utc
from app.schemas import (
    ArticleDetail,
    ClusterOut,
    ComposeIn,
    ComposePickedIn,
    DraftJobOut,
    RawArticleDetail,
    RawArticleOut,

)
from app.services import draft_jobs, scan_store
from app.services.llm.router import LLMError
from app.services.writer import MAX_COMPOSE_SOURCES, generate_for_cluster, generate_from_sources, style_note_for

router = APIRouter(prefix="/api", tags=["stories"], dependencies=[Depends(require_admin)])


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _cluster_out(c: StoryCluster) -> ClusterOut:
    out = ClusterOut.model_validate(c, from_attributes=True)
    arts = sorted(c.articles, key=lambda a: a.fetched_at, reverse=True)
    out.articles = [RawArticleOut.model_validate(a).model_copy(update={"has_text": bool(a.text)}) for a in arts]
    out.article_count = len(arts)
    out.outlets = sorted({a.source.name for a in arts})
    out.generated_id = c.generated[0].id if c.generated else None
    published = _published(c)
    if published is not None:
        since = as_utc(published.reviewed_at)
        out.published_id, out.published_at = published.id, since
        out.new_since_published = sum(1 for a in arts if as_utc(a.fetched_at) > since)
        update = next((g for g in c.generated if g.status == "draft" and as_utc(g.created_at) > since), None)
        out.update_draft_id = update.id if update else None
    return out


def _published(c: StoryCluster) -> GeneratedArticle | None:
    pub = [g for g in c.generated if g.status == "published" and g.reviewed_at]
    return max(pub, key=lambda g: as_utc(g.reviewed_at)) if pub else None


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
        .where(or_(StoryCluster.first_seen >= since, StoryCluster.updated_at >= since))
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


@router.post("/stories/{cluster_id}/update", response_model=ArticleDetail, status_code=201)
def write_story_update(cluster_id: int, db: Session = Depends(get_db)):
    """Write an updated version of a published story from the articles that arrived after it was published.

    The result is a new draft for review; the published article is left untouched."""
    c = db.get(StoryCluster, cluster_id)
    if not c:
        raise HTTPException(404, "Story not found")
    published = _published(c)
    if published is None:
        raise HTTPException(409, "This story has no published article to update yet.")
    since = as_utc(published.reviewed_at)
    fresh = sorted(
        (a for a in c.articles if as_utc(a.fetched_at) > since and a.text),
        key=lambda a: a.fetched_at, reverse=True,
    )
    if not fresh:
        raise HTTPException(
            409, "No new article with readable text has arrived since it was published, so there is nothing to add yet."
        )
    # Newest reporting first (one per outlet), then the sources the published version was built from.
    sources, outlets = [], set()
    for a in fresh:
        if a.source_id not in outlets:
            sources.append(a)
            outlets.add(a.source_id)
    sources += [a for a in published.sources if a.text and a not in sources]
    sources = sources[:MAX_COMPOSE_SOURCES]
    photo = (
        [{"url": published.image_url, "thumb": published.image_url, "credit": published.image_credit or "",
          "link": published.image_url, "provider": "published", "license": "Used in the published version", "safe": True}]
        if published.image_url else None
    )
    try:
        gen = generate_from_sources(
            db, sources, cluster=c, previous=published, writer_prompt="update_writer", provided_images=photo
        )
    except LLMError as e:
        db.rollback()
        raise HTTPException(503, str(e)) from e
    gen.reviewer_notes = (
        f"Update of published article #{published.id} (\"{published.headline[:120]}\"), "
        f"adding {plural(len(fresh), 'new article')}. When approved, replace the published version with this one."
    )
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


def _streams(db: Session, jobs: list[DraftJob]) -> dict[int, str]:
    """{job id: the news list it belongs to}: its desk item's, else its draft's, else Potomac24."""
    item_of = {j.id: (j.request or {}).get("desk_item_id") for j in jobs}
    items = dict(db.execute(select(DeskItem.id, DeskItem.stream).where(DeskItem.id.in_({i for i in item_of.values() if i}))).all())
    drafts = dict(db.execute(select(GeneratedArticle.id, GeneratedArticle.stream).where(GeneratedArticle.id.in_({j.article_id for j in jobs if j.article_id}))).all())
    return {j.id: items.get(item_of[j.id]) or drafts.get(j.article_id) or "p24" for j in jobs}


def _job_out(job: DraftJob) -> DraftJobOut:
    req = job.request
    cards = req.get("opportunity_ids") or []
    if req.get("signal_ids"):  # Scoop Radar: public filings and awards
        return DraftJobOut.model_validate(job).model_copy(update={"picked": len(req["signal_ids"]), "origin": "signals"})
    if req.get("desk_item_id"):  # Daily desk: one item from the Potomac24 list
        return DraftJobOut.model_validate(job).model_copy(update={"picked": 1, "origin": "desk"})
    if req.get("workspace_id"):  # written from an editorial workspace: "picked" = parts of material read
        return DraftJobOut.model_validate(job).model_copy(update={"picked": job.used, "origin": "workspace"})
    return DraftJobOut.model_validate(job).model_copy(
        update={"picked": len(cards) or len(req.get("items", [])), "origin": "cards" if cards else "picks"}
    )


@router.post("/stories/compose-picked", response_model=DraftJobOut, status_code=202)
def compose_picked(body: ComposePickedIn, db: Session = Depends(get_db)):
    """Start writing one draft from articles picked in a scan. Returns at once; the job runs in the
    background and GET /api/draft-jobs shows its progress."""
    items = list({str(i.url): i.model_dump(mode="json") for i in body.items}.values())  # same article picked twice
    urls = [i["url"] for i in items]
    if scan_store.writing_now(db, urls):
        raise HTTPException(409, "A draft from these articles is being written right now. It appears in the Review queue in a minute or two.")
    if not body.force:
        existing = scan_store.existing_draft(db, urls)
        if existing is not None:
            what = "this article" if len(urls) == 1 else "these articles"
            raise HTTPException(
                409,
                {
                    "message": f"A draft from {what} already exists: \"{existing.headline[:140]}\". Open it instead of "
                    "writing (and paying for) it again, or choose Write again for a new version.",
                    "article_id": existing.id,
                    "article_status": existing.status,
                },
            )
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
        .limit(100)
    ).all()
    streams = _streams(db, jobs)
    return [_job_out(j).model_copy(update={"stream": streams[j.id]}) for j in jobs]


def _get_job(db: Session, job_id: int) -> DraftJob:
    job = db.get(DraftJob, job_id)
    if job is None:
        raise HTTPException(404, "That writing job no longer exists")
    return job


@router.post("/draft-jobs/{job_id}/retry", response_model=DraftJobOut, status_code=202)
def retry_draft_job(job_id: int, db: Session = Depends(get_db)):
    old = _get_job(db, job_id)
    if old.status == draft_jobs.WAITING:  # Start now: don't wait for the timer (it waits again if the AI is still busy)
        return _job_out(draft_jobs.start_now(db, old))
    if old.status != "failed":
        raise HTTPException(409, "Only a failed or waiting job can be tried again")
    old.dismissed = True
    return _job_out(draft_jobs.create(db, old.request, title=old.title))


@router.post("/draft-jobs/{job_id}/dismiss", status_code=204)
def dismiss_draft_job(job_id: int, db: Session = Depends(get_db)):
    job = _get_job(db, job_id)
    if job.status in ("queued", "running"):
        raise HTTPException(409, "This story is still being written; it can be cleared once it finishes")
    if job.status == draft_jobs.WAITING:  # stop waiting: it won't start again
        draft_jobs.cancel_waiting(db, job)
        return
    job.dismissed = True
    db.commit()


@router.post("/draft-jobs/clear-finished", status_code=204)
def clear_finished_draft_jobs(stream: Literal["p24", "general", "medtech"] | None = None, db: Session = Depends(get_db)):
    """Hide the finished ones: of one news list, or of all of them."""
    jobs = db.scalars(select(DraftJob).where(DraftJob.status.in_(["done", "failed"]), DraftJob.dismissed.is_(False))).all()
    streams = _streams(db, jobs) if stream else {}
    for job in jobs:
        if stream is None or streams[job.id] == stream:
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
