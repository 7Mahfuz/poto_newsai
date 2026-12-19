from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db
from app.models import GeneratedArticle, PipelineRun, RawArticle, Source, StoryCluster
from app.schemas import RunOut
from app.services import daily_desk

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"], dependencies=[Depends(require_admin)])


def _hour_buckets(rows, now: datetime, hours: int = 24) -> list[int]:
    buckets = [0] * hours
    for (ts,) in rows:
        if ts is None:
            continue
        idx = hours - 1 - int((now - ts).total_seconds() // 3600)
        if 0 <= idx < hours:
            buckets[idx] += 1
    return buckets


@router.get("")
def dashboard(db: Session = Depends(get_db)):
    s = get_settings()
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(hours=24)

    status_counts = dict(db.execute(select(GeneratedArticle.status, func.count()).group_by(GeneratedArticle.status)).all())
    health = dict(
        db.execute(select(Source.health, func.count()).where(Source.active.is_(True)).group_by(Source.health)).all()
    )
    fetched = db.execute(select(RawArticle.fetched_at).where(RawArticle.fetched_at >= day_ago)).all()
    generated = db.execute(select(GeneratedArticle.created_at).where(GeneratedArticle.created_at >= day_ago)).all()
    fetched_b, generated_b = _hour_buckets(fetched, now), _hour_buckets(generated, now)
    series = [
        {
            # "at": ISO time so the browser can label hours in the editor's own timezone ("hour" is UTC, kept for old clients).
            "at": (now - timedelta(hours=23 - i)).replace(minute=0, second=0, microsecond=0).isoformat(),
            "hour": (now - timedelta(hours=23 - i)).strftime("%H:00"),
            "fetched": fetched_b[i],
            "generated": generated_b[i],
        }
        for i in range(24)
    ]
    categories = db.execute(
        select(GeneratedArticle.category, func.count()).group_by(GeneratedArticle.category).order_by(func.count().desc()).limit(8)
    ).all()
    avg_orig = db.scalar(select(func.avg(GeneratedArticle.originality_score)))
    multi_source = db.scalar(
        select(func.count()).select_from(
            select(RawArticle.cluster_id)
            .where(RawArticle.cluster_id.is_not(None), RawArticle.fetched_at >= day_ago)
            .group_by(RawArticle.cluster_id)
            .having(func.count(func.distinct(RawArticle.source_id)) >= 2)
            .subquery()
        )
    )
    runs = db.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(8)).all()
    latest_drafts = db.scalars(
        select(GeneratedArticle).where(GeneratedArticle.status == "draft").order_by(GeneratedArticle.created_at.desc()).limit(5)
    ).all()
    # The hourly GitHub Actions cron fires at :MM (pipeline.yml); scheduled runs can start a few minutes late.
    next_run = now.replace(minute=s.pipeline_cron_minute, second=0, microsecond=0)
    if next_run <= now:
        next_run += timedelta(hours=1)

    return {
        "articles": {
            "draft": status_counts.get("draft", 0),
            "approved": status_counts.get("approved", 0),
            "published": status_counts.get("published", 0),
            "rejected": status_counts.get("rejected", 0),
            "today": sum(generated_b),
        },
        "raw_today": sum(fetched_b),
        "sources": {
            "active": sum(health.values()),
            "total": db.scalar(select(func.count(Source.id)).where(Source.type != "manual")) or 0,
            "health": health,
        },
        "stories": {
            "open": db.scalar(select(func.count(StoryCluster.id)).where(StoryCluster.status.in_(["collecting", "ready"]))) or 0,
            "multi_source_today": multi_source or 0,
        },
        "avg_originality": round(float(avg_orig), 3) if avg_orig is not None else None,
        "series": series,
        "categories": [{"name": c, "count": n} for c, n in categories],
        "runs": [RunOut.model_validate(r).model_dump(mode="json") for r in runs],
        "latest_drafts": [{"id": a.id, "headline": a.headline, "created_at": a.created_at, "image_url": a.image_url} for a in latest_drafts],
        "next_run_at": next_run,
        "auto_news": daily_desk.auto_news_enabled(db),
        "providers": {
            "gemini_web": bool(s.gemini_web_url and s.gemini_web_key),
            "gemini": bool(s.gemini_keys),
            "groq": bool(s.groq_keys),
            "freemodel": bool(s.freemodel_keys),
            "bynara": bool(s.bynara_keys),
            "tokenharbor": bool(s.tokenharbor_keys),
            "openrouter": bool(s.openrouter_keys),
            "pexels": bool(s.pexels_api_key),
            "unsplash": bool(s.unsplash_access_key),
            "github_actions": bool(s.github_token and s.github_repo),
        },
    }
