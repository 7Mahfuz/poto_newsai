"""The dashboard: a summary of the Potomac24 news and of Maryland MedTech, nothing else."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db
from app.models import DeskItem, GeneratedArticle, PipelineRun, as_utc
from app.services import daily_desk, medtech_news, review_state
from app.services.llm.router import get_router

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"], dependencies=[Depends(require_admin)])

LATEST = 6


def _news(db: Session, stream: str, since: datetime) -> dict:
    """How many drafts of this news are in each state, how many were written since then, and the newest in review."""
    mine = GeneratedArticle.stream == stream
    counts = dict(db.execute(select(GeneratedArticle.status, func.count()).where(mine).group_by(GeneratedArticle.status)).all())
    latest = db.scalars(
        select(GeneratedArticle).where(mine, GeneratedArticle.status == "draft").order_by(GeneratedArticle.created_at.desc()).limit(LATEST)
    ).all()
    ids = [a.id for a in latest]
    names = dict(db.execute(select(DeskItem.article_id, DeskItem.org_name).where(DeskItem.article_id.in_(ids)).order_by(DeskItem.id.desc())).all()) if ids else {}
    return {
        **{k: counts.get(k, 0) for k in ("draft", "approved", "published")},
        "needs": review_state.counts(db, stream),
        "today": db.scalar(select(func.count(GeneratedArticle.id)).where(mine, GeneratedArticle.created_at >= since)) or 0,
        "latest": [{"id": a.id, "headline": a.headline, "created_at": as_utc(a.created_at), "image_url": a.image_url, "org_name": names.get(a.id)}
                   for a in latest],
    }


@router.get("")
def dashboard(db: Session = Depends(get_db)):
    s = get_settings()
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(hours=24)
    # The hourly GitHub Actions cron fires at :MM (pipeline.yml); scheduled runs can start a few minutes late.
    next_run = now.replace(minute=s.pipeline_cron_minute, second=0, microsecond=0)
    if next_run <= now:
        next_run += timedelta(hours=1)
    run = db.scalar(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(1))
    return {
        "auto_news": daily_desk.auto_news_enabled(db),
        "ai_ready": any(p.available() for p in get_router().providers.values()),
        "checking": bool(run and run.status == "running"),
        "last_check_at": as_utc(run.finished_at or run.started_at) if run else None,
        "next_run_at": next_run,
        "p24": _news(db, "p24", day_ago),
        "medtech": {**_news(db, medtech_news.STREAM, day_ago), **medtech_news.summary(db)},
    }
