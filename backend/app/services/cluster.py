"""Group raw articles about the same event (across outlets) into story clusters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.models import GeneratedArticle, RawArticle, StoryCluster, as_utc
from app.services.embeddings import cosine, embed_texts, similarity_threshold, weighted_centroid

FULL_TEXT_CHARS = 800
# A published story keeps collecting follow-up articles this long after it was published ("living story"),
# so editors can see there is news to add and write an update instead of a second, separate story.
LIVING_STORY_DAYS = 7


def best_match(vec, clusters: list[tuple[int, list[float]]], threshold: float) -> int | None:
    best_id, best_sim = None, threshold
    for cid, centroid in clusters:
        sim = cosine(vec, centroid)
        if sim >= best_sim:
            best_id, best_sim = cid, sim
    return best_id


def embedding_text(a: RawArticle) -> str:
    return f"{a.title}\n{(a.feed_summary or '')[:500]}\n{(a.text or '')[:1500]}"


def cluster_new_articles(db: Session) -> dict:
    s = get_settings()
    pending = list(
        db.scalars(select(RawArticle).where(RawArticle.status == "extracted", RawArticle.cluster_id.is_(None)))
    )
    if not pending:
        return {"clustered": 0, "new_clusters": 0}

    vectors, provider = embed_texts([embedding_text(a) for a in pending])
    threshold = similarity_threshold(provider)
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=s.cluster_window_hours)
    recently_published = exists().where(
        GeneratedArticle.cluster_id == StoryCluster.id,
        GeneratedArticle.status == "published",
        GeneratedArticle.reviewed_at >= now - timedelta(days=LIVING_STORY_DAYS),
    )
    open_clusters = list(
        db.scalars(
            select(StoryCluster).where(
                StoryCluster.embedding_provider == provider,
                or_(
                    and_(StoryCluster.first_seen >= since, StoryCluster.status.in_(["collecting", "ready"])),
                    # Generated stories never re-enter "ready" (no automatic second draft); they only collect.
                    and_(StoryCluster.status == "generated", recently_published),
                ),
            )
        )
    )
    centroids = {c.id: list(c.centroid) for c in open_clusters if c.centroid is not None}
    # How many articles each centroid already averages, so a newcomer gets weight 1/(n+1). (Before, the
    # stored centroid counted as a single article and every arrival pulled it ~50% toward itself.)
    sizes: dict[int, int] = dict(
        db.execute(
            select(RawArticle.cluster_id, func.count())
            .where(RawArticle.cluster_id.in_(list(centroids)), RawArticle.embedding.is_not(None))
            .group_by(RawArticle.cluster_id)
        ).all()
    ) if centroids else {}
    changed: set[int] = set()
    new_clusters = 0

    for article, vec in zip(pending, vectors):
        article.embedding = vec
        article.embedding_provider = provider
        cid = best_match(vec, list(centroids.items()), threshold)
        if cid is None:
            cluster = StoryCluster(title=article.title, centroid=vec, embedding_provider=provider)
            db.add(cluster)
            db.flush()
            cid = cluster.id
            new_clusters += 1
            centroids[cid], sizes[cid] = vec, 1
        else:
            n = max(1, sizes.get(cid, 1))
            centroids[cid] = weighted_centroid(centroids[cid], n, vec)
            sizes[cid] = n + 1
        changed.add(cid)
        article.cluster_id = cid
        article.status = "clustered"

    for cid in changed:
        db.get(StoryCluster, cid).centroid = centroids[cid]
    db.commit()
    return {"clustered": len(pending), "new_clusters": new_clusters, "embeddings": provider}


# A failed story is retried at most hourly, up to this many automatic attempts in total. Without a cap, a
# story that always fails (e.g. the writer keeps returning an empty body) used LLM quota every hour forever.
# Editors can still try again by hand from Stories.
MAX_GENERATION_ATTEMPTS = 3


def mark_ready_clusters(db: Session) -> list[StoryCluster]:
    """A cluster is ready when >= 2 outlets cover it, or one outlet's story has aged past the wait.

    Only stories inside the clustering window are considered: older ones can no longer gain coverage,
    and re-scanning them every run grew without bound."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    ready: list[StoryCluster] = []
    retry_failed = (
        (StoryCluster.status == "failed")
        & (StoryCluster.updated_at < now - timedelta(hours=1))
        & (StoryCluster.generation_attempts < MAX_GENERATION_ATTEMPTS)
    )
    open_recent = StoryCluster.status.in_(["collecting", "ready"]) & (
        StoryCluster.first_seen >= now - timedelta(hours=s.cluster_window_hours)
    )
    candidates = (
        select(StoryCluster)
        .where(open_recent | retry_failed)
        .options(selectinload(StoryCluster.articles), selectinload(StoryCluster.generated))
    )
    for c in db.scalars(candidates):
        if c.generated:  # already has a draft (e.g. written by hand from Stories while a run was going)
            continue
        outlets = {a.source_id for a in c.articles if a.text}
        # Need at least one full article; feed summaries alone are too thin to write from.
        if not outlets or not any(len(a.text or "") >= FULL_TEXT_CHARS for a in c.articles):
            continue
        aged = now - as_utc(c.first_seen) >= timedelta(hours=s.single_source_after_hours)
        if len(outlets) >= 2 or aged:
            c.status = "ready"
            ready.append(c)
    db.commit()
    # Most-covered stories first
    ready.sort(key=lambda c: len({a.source_id for a in c.articles}), reverse=True)
    return ready
