"""The news pipeline. Progress is written to `pipeline_runs.current_step` so the dashboard can show a live stepper.

Every run: scan -> write (the daily desk: the Potomac24 list, see services/daily_desk.py).
Only when the free sources are switched on (Settings): then also fetch -> extract -> cluster -> generate over
the feeds on the Sources page.

Runs by itself (hourly loop in the API, GitHub cron, external cron) only while "Automatic news" is switched on in
Settings (off by default since 2026-12-18). "Collect new articles now" / "Check now" still run it on request."""

from __future__ import annotations

import logging
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import DeskItem, PipelineRun, RawArticle, Source, StoryCluster, as_utc
from app.services import claude, daily_desk, general_news, medtech_news, opportunity_story, pubdate
from app.services.cluster import cluster_new_articles, mark_ready_clusters
from app.services.extract import content_hash, fetch_and_extract
from app.services.fetch.http import Blocked, NotAllowed, client, reset_breakers
from app.services.sources import fetch_source
from app.services.llm.router import get_router
from app.services.writer import generate_for_cluster

log = logging.getLogger(__name__)
DESK_STEPS = ["scan", "write", "cards"]  # cards: stories from approved Funding / Pitch / Events cards
# General News (regional news websites, DC / MD / VA / PA): after the Potomac24 list, capped per run.
GENERAL_STEPS = ["general_scan", "general_write"]
MEDTECH_STEPS = ["medtech_scan", "medtech_write"]  # Maryland MedTech: after Potomac24, its pages every few hours
FREE_SOURCE_STEPS = ["fetch", "extract", "cluster", "generate"]
STEPS = DESK_STEPS + MEDTECH_STEPS + GENERAL_STEPS + FREE_SOURCE_STEPS
MAX_EXTRACT_PER_RUN = 80
MIN_SUMMARY_CHARS = 200
STALE_RUN = timedelta(minutes=45)


class AlreadyRunning(Exception):
    pass


AUTO_TRIGGERS = ("cron", "auto", "api")  # runs nobody pressed a button for
AUTO_OFF = "Automatic news is off (Settings > Automatic news): nothing is read or written by itself."


def auto_allowed(trigger: str) -> bool:
    """Whether a run with this trigger may start: one an editor started always; a scheduled one only while
    automatic news is switched on."""
    if trigger not in AUTO_TRIGGERS:
        return True
    with SessionLocal() as db:
        return daily_desk.auto_news_enabled(db)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _due(source: Source) -> bool:
    if source.last_fetched_at is None:
        return True
    return _now() - as_utc(source.last_fetched_at) >= timedelta(minutes=source.fetch_interval_min - 2)


def step_fetch(db: Session, run_errors: list, force: bool = False) -> dict:
    s = get_settings()
    stats = {"sources_checked": 0, "items_seen": 0, "new_articles": 0}
    sources = [src for src in db.scalars(select(Source).where(Source.active.is_(True))) if force or _due(src)]
    with client() as http:
        for src in sources:
            stats["sources_checked"] += 1
            try:
                res = fetch_source(
                    type=src.type,
                    url=src.url,
                    limit=s.max_items_per_source,
                    feed_url=src.feed_url,
                    selectors=src.selectors,
                    etag=src.etag,
                    last_modified=src.last_modified,
                    http=http,
                    known_urls=lambda urls: set(db.scalars(select(RawArticle.url).where(RawArticle.url.in_(urls)))),
                )
                src.feed_url = res.feed_url or src.feed_url
                src.etag, src.last_modified = res.etag, res.last_modified
                stats["items_seen"] += len(res.items)
                urls = [i.url for i in res.items]
                existing = set(db.scalars(select(RawArticle.url).where(RawArticle.url.in_(urls)))) if urls else set()
                for item in res.items:
                    if item.url in existing:
                        continue
                    existing.add(item.url)
                    db.add(
                        RawArticle(
                            source_id=src.id,
                            url=item.url,
                            title=item.title[:780],
                            author=(item.author or None) and item.author[:290],
                            published_at=item.published_at,
                            feed_summary=item.summary,
                            image_url=item.image_url,
                        )
                    )
                    stats["new_articles"] += 1
                src.health, src.last_error = ("ok" if res.items or res.method == "not-modified" else "warning"), None
            except Exception as e:  # noqa: BLE001
                # Refusals (403/429) and timeouts are often temporary: warn and retry next run.
                transient = isinstance(e, (Blocked, httpx.TimeoutException))
                src.health = "warning" if transient else "error"
                src.last_error = f"{type(e).__name__}: {e}"[:1000]
                run_errors.append({"step": "fetch", "source": src.name, "error": src.last_error})
            src.last_fetched_at = _now()
            db.commit()
    return stats


def _keep_text(db: Session, a: RawArticle, ex, stats: dict) -> None:
    """Store what was read of one article (or its feed summary when the page couldn't be read)."""
    text = ex.text if ex else None
    if not text and a.feed_summary and len(a.feed_summary) >= MIN_SUMMARY_CHARS:
        # Page unreachable: the feed's own summary still corroborates the story as a
        # supporting source (clusters need one full-text article before writing).
        text = a.feed_summary
        stats["summary_only"] += 1
    if not text:
        a.status = "failed"
        stats["failed"] += 1
        db.commit()
        return
    h = content_hash(text)
    if db.scalar(select(RawArticle.id).where(RawArticle.content_hash == h, RawArticle.id != a.id).limit(1)):
        a.status = "duplicate"
        stats["duplicates"] += 1
    else:
        a.status = "extracted"
        stats["extracted"] += 1
    a.text, a.content_hash = text, h
    if ex:
        a.author = a.author or (ex.author and ex.author[:290])
        a.published_at = pubdate.better(a.published_at, ex.published_at)
        a.image_url = a.image_url or ex.image_url
        a.links = ex.links or None
        a.images = ex.images
    else:  # feed summary only: it may still print the date
        a.published_at = pubdate.better(a.published_at, pubdate.from_text(text))
    a.source.articles_count = (a.source.articles_count or 0) + 1
    db.commit()


def _through_apify(db: Session, refused: list[RawArticle], stats: dict, run_errors: list) -> None:
    """Article pages the sites refused to the app, read through Apify in one run (owner, 2026-12-22: read every
    blocked page): at most APIFY_READER_PIPELINE_PAGES a run, the rest keep their feed summary."""
    from app.services.fetch import apify_reader

    cap = max(0, get_settings().apify_reader_pipeline_pages)
    batch = refused[:cap] if apify_reader.configured() else []
    read, error = apify_reader.read([a.url for a in batch], per_run=max(1, cap)) if batch else ({}, None)
    stats["via_apify"] = len(read)
    for a in refused:
        _keep_text(db, a, read.get(a.url), stats)
    missed = len(refused) - len(read)
    if missed:
        hosts = sorted({urlparse(a.url).netloc for a in refused if a.url not in read})
        why = error or ("over this run's limit (APIFY_READER_PIPELINE_PAGES)" if batch else "reading through Apify is off")
        run_errors.append({"step": "extract", "url": ", ".join(hosts)[:300],
                           "error": f"{missed} blocked page(s) not read through Apify: {why}"[:300]})


def step_extract(db: Session, run_errors: list) -> dict:
    stats = {"extracted": 0, "summary_only": 0, "failed": 0, "duplicates": 0, "via_apify": 0}
    timed_out: dict[str, int] = {}
    refused: list[RawArticle] = []
    pending = list(
        db.scalars(
            select(RawArticle).where(RawArticle.status == "new").order_by(RawArticle.fetched_at.desc()).limit(MAX_EXTRACT_PER_RUN)
        )
    )
    with client() as http:
        for a in pending:
            try:
                ex = fetch_and_extract(a.url, http)
            except NotAllowed:
                ex = None
            except Blocked:
                refused.append(a)  # read through Apify below, all in one run
                continue
            except httpx.TimeoutException:
                ex = None
                host = urlparse(a.url).netloc
                timed_out[host] = timed_out.get(host, 0) + 1
            except Exception as e:  # noqa: BLE001
                ex = None
                run_errors.append({"step": "extract", "url": a.url, "error": f"{type(e).__name__}: {e}"[:300]})
            _keep_text(db, a, ex, stats)
    if refused:
        _through_apify(db, refused, stats, run_errors)
    for host, n in timed_out.items():
        run_errors.append({"step": "extract", "url": host, "error": f"{n} page(s) took too long to answer; used feed summaries where available"})
    return stats


def step_generate(db: Session, run_errors: list, limit: int) -> dict:
    stats = {"ready_clusters": 0, "generated": 0, "failed": 0}
    ready = mark_ready_clusters(db)
    stats["ready_clusters"] = len(ready)
    if not any(p.available() for p in get_router().providers.values()):
        run_errors.append({"step": "generate", "error": "No AI keys configured (GEMINI_WEB_KEY / GEMINI_API_KEY / GROQ_API_KEY). Stories are waiting."})
        return stats
    for cluster in ready[:limit]:
        db.refresh(cluster)
        if cluster.status != "ready" or cluster.generated:
            continue  # written or ignored by an editor since this run picked it
        try:
            generate_for_cluster(db, cluster)
            stats["generated"] += 1
        except Exception as e:  # noqa: BLE001
            db.rollback()
            c = db.get(StoryCluster, cluster.id)
            c.status = "failed"
            c.generation_attempts = (c.generation_attempts or 0) + 1
            c.last_error = f"{type(e).__name__}: {e}"[:1000]
            db.commit()
            stats["failed"] += 1
            run_errors.append({"step": "generate", "cluster": cluster.id, "error": f"{type(e).__name__}: {e}"[:500]})
    return stats


# Any constant: identifies the "start a pipeline run" critical section across processes.
RUN_LOCK_KEY = 0x4E657773  # "News"


def start_run(db: Session, trigger: str) -> PipelineRun:
    """Create a run unless one is in progress. On Postgres the check-then-insert is serialized with a
    transaction-scoped advisory lock, so the hourly Action, "Run now" and an external cron can't both
    start a run at the same moment (which could write two drafts for one story)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RUN_LOCK_KEY})
    running = db.scalar(select(PipelineRun).where(PipelineRun.status == "running").order_by(PipelineRun.id.desc()).limit(1))
    if running and _now() - as_utc(running.started_at) < STALE_RUN:
        raise AlreadyRunning(f"Run #{running.id} is still in progress")
    if running:  # crashed run (e.g. worker killed) - close it
        running.status, running.finished_at = "failed", _now()
    run = PipelineRun(trigger=trigger, status="running", current_step="fetch", stats={}, errors=[])
    db.add(run)
    db.commit()
    return run


def execute(run_id: int, *, force_fetch: bool = False) -> PipelineRun:
    """Run the steps. A scheduled run (automatic news) uses the free AI only; one an editor started may use Claude."""
    with SessionLocal() as db:
        trigger = db.scalar(select(PipelineRun.trigger).where(PipelineRun.id == run_id))
    if trigger in AUTO_TRIGGERS:
        with claude.free_ai_only():
            return _execute(run_id, force_fetch=force_fetch)
    return _execute(run_id, force_fetch=force_fetch)


def _execute(run_id: int, *, force_fetch: bool = False) -> PipelineRun:
    s = get_settings()
    db = SessionLocal()
    run = db.get(PipelineRun, run_id)
    errors: list = []
    stats: dict = {}
    reset_breakers()
    try:
        auto = daily_desk.auto_news_enabled(db)
        if not (s.general_auto and auto):
            daily_desk.park_general(db)
        steps = (
            DESK_STEPS
            + (MEDTECH_STEPS if s.medtech_auto and auto else [])
            + (GENERAL_STEPS if s.general_news_enabled and s.general_auto and auto else [])
            + (FREE_SOURCE_STEPS if daily_desk.free_sources_enabled(db) else [])
        )
        for step in steps:
            run.current_step = step
            db.commit()
            if step == "scan":
                # This run writes the fresh ones next (a run is always started on purpose or by the hourly switch).
                stats["scan"] = daily_desk.step_scan(db, errors, queue_fresh=True)
            elif step == "write":
                stats["write"] = daily_desk.step_write(db, errors, s.desk_max_drafts_per_run)
            elif step == "medtech_scan":
                if medtech_news.scan_due(db):
                    stats["medtech_scan"] = medtech_news.step_scan(db, errors)
                    medtech_news.mark_scanned(db)
            elif step == "medtech_write":
                if not (stats.get("write") or {}).get("ai_busy"):
                    stats["medtech_write"] = medtech_news.step_write(db, errors)
            elif step == "general_scan":
                stats["general_scan"] = daily_desk.step_scan_general(db, errors)
            elif step == "general_write":
                if (stats.get("write") or {}).get("ai_busy"):
                    # The AI is rate-limited already: Potomac24 drafts go first, general news waits for the next run.
                    stats["general_write"] = {"written": 0, "skipped": 0, "failed": 0, "ai_busy": True, "waiting":
                                              db.query(DeskItem).filter(DeskItem.stream == "general", DeskItem.status == "queued").count()}
                else:
                    stats["general_write"] = general_news.step_write(db, errors, s.general_max_drafts_per_run)
            elif step == "cards":
                stats["cards"] = opportunity_story.step_cards(db, errors)
            elif step == "fetch":
                stats["fetch"] = step_fetch(db, errors, force=force_fetch)
            elif step == "extract":
                stats["extract"] = step_extract(db, errors)
            elif step == "cluster":
                stats["cluster"] = cluster_new_articles(db)
            elif step == "generate":
                stats["generate"] = step_generate(db, errors, s.max_clusters_per_run)
            run.stats = dict(stats)
            run.errors = list(errors)
            db.commit()
        if not auto:
            # Written up to this run's cap; the rest are listed with Write draft instead of waiting for an hourly run.
            daily_desk.park_queued(db, "p24")
        run.status = "partial" if errors else "success"
    except Exception as e:  # noqa: BLE001
        db.rollback()
        run = db.get(PipelineRun, run_id)
        errors.append({"step": run.current_step, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]})
        run.status = "failed"
    run.current_step = "done"
    run.stats, run.errors = stats, errors
    run.finished_at = _now()
    db.commit()
    db.close()
    return run


class AutoOff(Exception):
    pass


def run_pipeline(trigger: str = "cron", force_fetch: bool = False) -> PipelineRun:
    """Raises AutoOff for a scheduled run while automatic news is switched off."""
    if not auto_allowed(trigger):
        raise AutoOff(AUTO_OFF)
    with SessionLocal() as db:
        run = start_run(db, trigger)
    return execute(run.id, force_fetch=force_fetch)


# ---- hourly run inside the API -----------------------------------------------------------------------------

AUTO_POLL_SECONDS = 5 * 60


def auto_run_due(db: Session, every: timedelta) -> bool:
    """Whether it's time for the in-server hourly run: no run of any kind (GitHub Action, "Run now", this loop)
    started within `every`. So the Action and this loop share the hour instead of both spending AI quota."""
    last = db.scalar(select(PipelineRun.started_at).order_by(PipelineRun.id.desc()).limit(1))
    return last is None or _now() - as_utc(last) >= every


def start_auto_run() -> None:
    """Check for new news every PIPELINE_AUTO_RUN_MINUTES while the server is awake (a sleeping free server runs
    soon after it wakes, if the last run is over an hour old), only while "Automatic news" is switched on. Only the
    list scan, drafts and free sources: never Apify, which is started from the UI only."""
    every = timedelta(minutes=max(10, get_settings().pipeline_auto_run_minutes))

    def loop() -> None:
        time.sleep(120)  # let the server finish starting
        while True:
            try:
                with SessionLocal() as db:
                    due = daily_desk.auto_news_enabled(db) and auto_run_due(db, every)
                if due:
                    run = run_pipeline(trigger="auto")
                    log.info("Hourly news run #%s: %s %s", run.id, run.status, run.stats)
            except (AlreadyRunning, AutoOff) as e:
                log.info("Hourly news run skipped: %s", e)
            except Exception as e:  # noqa: BLE001 - try again next time
                log.warning("Hourly news run failed: %s", e)
            time.sleep(AUTO_POLL_SECONDS)

    threading.Thread(target=loop, name="pipeline-auto-run", daemon=True).start()
