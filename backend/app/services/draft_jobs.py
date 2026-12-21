"""Write stories from picked articles in the background, so the editor isn't stuck waiting on a dialog.

Each job is a row in draft_jobs that the UI polls. Jobs run in a small thread pool inside the API
process: two at a time (the AI providers rate-limit), the rest wait as "queued". A restart loses the
threads, so jobs left queued/running at startup are marked failed with a "Try again" hint.

When the AI providers are rate-limited, a job doesn't fail: it goes "waiting" and a small background loop
starts it again by itself once every other story has finished and the AI keys have cooled down, waiting a
little longer each time (2, 4, 8, 15, then 30 minutes). Waiting jobs survive a restart. After about ten
hours of waiting it gives up and shows Try again.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import DraftJob
from app.services.llm.router import LLMError
from app.services.opportunity_story import StoryError, draft_from_cards
from app.services.picked import Pick, store_picks
from app.services.writer import generate_from_sources, style_note_for

log = logging.getLogger(__name__)

WORKERS = 2
STALE_AFTER = timedelta(minutes=20)  # a job "running" longer than this was lost (e.g. the server restarted)
QUEUED_STALE_AFTER = timedelta(hours=12)  # queued this long (counted from creation, so waits included): lost
INTERRUPTED = "Interrupted because the server restarted. Press Try again."
WAITING = "waiting"
UNFINISHED = ("queued", "running", WAITING)
WAIT_STEPS_MIN = (2, 4, 8, 15, 30)  # gap before the 1st, 2nd, ... retry; the last one repeats
MAX_AI_WAITS = 24  # about ten hours of waiting, then it gives up and shows Try again
RESUME_EVERY_S = 30
GAVE_UP = "The AI providers stayed busy (rate-limited) for hours, so it stopped waiting. Press Try again later."

_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="draft-job")
session_factory = SessionLocal  # tests point this at their own database


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create(db: Session, request: dict, title: str | None = None) -> DraftJob:
    items = request.get("items") or []
    title = title or (items[0]["title"] if items else "Story")
    job = DraftJob(
        title=title[:800], status="queued", request=request, used=0, dismissed=False, workspace_id=request.get("workspace_id")
    )
    db.add(job)
    db.commit()
    start(job.id)
    return job


def start(job_id: int) -> None:
    _pool.submit(run, job_id)


def is_ai_busy(e: BaseException) -> bool:
    """The AI providers turned us away for now (rate limit / quota): worth waiting for, not a real failure."""
    msg = str(e)
    low = msg.lower()
    return ("rate" in low and "limit" in low) or "429" in msg or "quota" in low or "resource_exhausted" in low


def _friendly(e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    if is_ai_busy(e):
        return "The AI providers are busy (rate-limited). Wait a minute, then press Try again."
    if "not configured" in low or "no ai keys" in low:
        return "No AI provider is configured on the server, so nothing can be written."
    return msg[:500]


def run(job_id: int) -> None:
    with session_factory() as db:
        job = db.get(DraftJob, job_id)
        if job is None or job.status != "queued":
            return
        job.status, job.step, job.started_at = "running", "reading", _now()
        db.commit()
        try:
            req = job.request
            if req.get("desk_item_id"):
                _run_desk(db, job_id, req)
                return
            if req.get("workspace_id"):
                _run_workspace(db, job_id, req)
                return
            if req.get("opportunity_ids"):
                _run_cards(db, job_id, req)
                return
            if req.get("signal_ids"):
                _run_signals(db, job_id, req)
                return
            picks = [
                Pick(
                    url=i["url"], title=i["title"], outlet=i["outlet"], feed_url=i.get("feed_url"),
                    category=i.get("category") or "General", summary=i.get("summary"),
                    published_at=datetime.fromisoformat(i["published_at"]) if i.get("published_at") else None,
                    image_url=i.get("image_url"),
                )
                for i in req["items"]
            ]
            sources, skipped = store_picks(db, picks, via_apify=True)  # blocked sites: through Apify
            skipped_rows = [{"url": s.url, "title": s.title, "reason": s.reason} for s in skipped]
            if not sources:
                db.rollback()  # drop any holder source store_picks created
                job = db.get(DraftJob, job_id)
                job.skipped = skipped_rows
                _fail(db, job, "None of the picked articles could be read in full, so there was nothing to write from. Pick other articles.")
                return
            job.skipped, job.used, job.step = skipped_rows, len(sources), "writing"
            db.commit()  # keep the stored articles even if the AI step fails, so a retry doesn't re-download them
            gen = generate_from_sources(db, sources, style_note=style_note_for(req.get("tone", "neutral"), req.get("note")))
            job = db.get(DraftJob, job_id)
            job.status, job.step, job.finished_at = "done", None, _now()
            job.article_id, job.headline = gen.id, gen.headline[:500]
            db.commit()
        except Exception as e:  # noqa: BLE001 - a job must always end, or the UI spins forever
            db.rollback()
            if is_ai_busy(e):
                log.info("Draft job %s: AI rate-limited, waiting to start again (%s)", job_id, str(e)[:200])
                _wait_for_ai(db, db.get(DraftJob, job_id))
            elif isinstance(e, LLMError):
                _fail(db, db.get(DraftJob, job_id), _friendly(e))
            else:
                log.exception("Draft job %s failed", job_id)
                _fail(db, db.get(DraftJob, job_id), _unexpected(e))


def _unexpected(e: Exception) -> str:
    """A crash the editor can act on: plain words, no SQL or stack details (those are in the server log)."""
    from sqlalchemy.exc import SQLAlchemyError

    if isinstance(e, SQLAlchemyError):
        return "The database was busy or out of reach while saving the draft. Press Retry in a minute."
    first = str(e).strip().splitlines()[0][:200] if str(e).strip() else ""
    return f"Something went wrong ({type(e).__name__}{': ' + first if first else ''}). Press Retry; if it happens again, the details are in the server log."


def _run_cards(db: Session, job_id: int, req: dict) -> None:
    """A story from Funding / Pitch competition cards: nothing to download, straight to writing."""
    job = db.get(DraftJob, job_id)
    job.used, job.step = len(req["opportunity_ids"]), "writing"
    db.commit()
    try:
        gen = draft_from_cards(db, req["opportunity_ids"], style_note=style_note_for(req.get("tone", "neutral"), req.get("note")))
    except StoryError as e:  # a card was deleted, hidden or closed since the job was queued
        db.rollback()
        _fail(db, db.get(DraftJob, job_id), str(e))
        return
    job = db.get(DraftJob, job_id)
    job.status, job.step, job.finished_at = "done", None, _now()
    job.article_id, job.headline = gen.id, gen.headline[:500]
    db.commit()


def _run_desk(db: Session, job_id: int, req: dict) -> None:
    """A Daily desk item an editor asked for: read, write, file under potomac24.com categories, AI picture."""
    from app.models import DeskItem
    from app.services import daily_desk

    item = db.get(DeskItem, req["desk_item_id"])
    if item is None:
        _fail(db, db.get(DraftJob, job_id), "That item was removed from the desk, so there's nothing to write from.")
        return
    item_id = item.id
    try:
        gen = daily_desk.write_item(db, item, base_url=req.get("base_url"))
    except daily_desk.DeskSkip as e:
        item = db.get(DeskItem, item_id)
        item.status, item.error = "skipped", str(e)
        job = db.get(DraftJob, job_id)
        job.skipped = [{"url": item.url, "title": item.title, "reason": str(e)}]
        _fail(db, job, f"{e} Pick another item.")
        return
    except Exception as e:
        db.rollback()
        item = db.get(DeskItem, item_id)
        if item is not None:
            if is_ai_busy(e):  # the job waits for the AI; the item stays "writing" so the hourly run leaves it alone
                item.status, item.error = "writing", "Waiting for the AI (rate-limited); it starts again by itself."
            else:
                item.status, item.error = "failed", daily_desk.friendly_error(e)
            db.commit()
        raise
    item = db.get(DeskItem, item_id)
    item.status, item.article_id, item.error = "drafted", gen.id, None
    job = db.get(DraftJob, job_id)
    job.status, job.step, job.finished_at, job.used = "done", None, _now(), 1
    job.article_id, job.headline = gen.id, gen.headline[:500]
    db.commit()


def _run_signals(db: Session, job_id: int, req: dict) -> None:
    """A story from Scoop Radar records: the filing's or award's facts, straight to the scoop writer."""
    from app.services.radar import RadarError, draft_from_signals

    job = db.get(DraftJob, job_id)
    job.used, job.step = len(req["signal_ids"]), "writing"
    db.commit()
    try:
        gen = draft_from_signals(db, req["signal_ids"], style_note=style_note_for(req.get("tone", "neutral"), req.get("note")))
    except RadarError as e:
        db.rollback()
        _fail(db, db.get(DraftJob, job_id), str(e))
        return
    job = db.get(DraftJob, job_id)
    job.status, job.step, job.finished_at = "done", None, _now()
    job.article_id, job.headline = gen.id, gen.headline[:500]
    db.commit()


def create_for_workspace(db: Session, workspace_id: int, title: str, request: dict) -> DraftJob:
    job = DraftJob(
        title=title[:800], status="queued", request={**request, "workspace_id": workspace_id}, used=0, dismissed=False,
        workspace_id=workspace_id,
    )
    db.add(job)
    db.commit()
    start(job.id)
    return job


def _run_workspace(db: Session, job_id: int, req: dict) -> None:
    """A story from an editorial workspace: its transcripts and documents, its speakers, the house style."""
    from app.models import Workspace
    from app.services import workspace as ws_svc
    from app.services.transcript import draft_from_sections

    ws = db.get(Workspace, req["workspace_id"])
    if ws is None:
        _fail(db, db.get(DraftJob, job_id), "The workspace was deleted, so there's nothing to write from.")
        return
    try:
        sections = ws_svc.article_sections(db, ws)
    except ws_svc.WorkspaceError as e:
        _fail(db, db.get(DraftJob, job_id), str(e))
        return
    job = db.get(DraftJob, job_id)
    job.used = len(sections)
    db.commit()

    def on_step(step: str) -> None:
        # A separate session: committing this one would also commit the half-written draft's parts.
        # Only a progress note, so it never stops the draft (SQLite, for one, locks while the draft is mid-write).
        try:
            with session_factory() as other:
                j = other.get(DraftJob, job_id)
                if j is not None:
                    j.step = "writing" if step == "writing" else "reading"
                    other.commit()
        except Exception as e:  # noqa: BLE001
            log.info("Draft job %s: progress not saved (%s); carrying on", job_id, type(e).__name__)

    gen = draft_from_sections(
        db,
        sections,
        event=ws_svc.event_of(ws),
        style_note=ws_svc.style_note(db, req.get("tone", "neutral"), req.get("note")),
        provided_images=ws_svc.provided_images(db, ws, req.get("base_url") or ""),
        extra_facts=ws_svc.speaker_facts(ws),
        on_step=on_step,
    )
    job = db.get(DraftJob, job_id)
    job.status, job.step, job.finished_at = "done", None, _now()
    job.article_id, job.headline = gen.id, gen.headline[:500]
    db.commit()
    ws_svc.record_article(db, req["workspace_id"], gen)


def _fail(db: Session, job: DraftJob, error: str) -> None:
    job.status, job.step, job.error, job.finished_at, job.retry_at = "failed", None, error, _now(), None
    db.commit()


def _release_desk_item(db: Session, job: DraftJob, error: str) -> None:
    """A desk job that stopped waiting: hand its item back to the desk (Write draft), not auto-retried."""
    from app.models import DeskItem

    item_id = (job.request or {}).get("desk_item_id")
    item = db.get(DeskItem, item_id) if item_id else None
    if item is not None and item.status == "writing":
        item.status, item.error = "older", error


def wait_minutes(waits: int) -> int:
    return WAIT_STEPS_MIN[min(max(waits, 1), len(WAIT_STEPS_MIN)) - 1]


def _wait_for_ai(db: Session, job: DraftJob) -> None:
    """The AI was rate-limited: park the job; resume_waiting() starts it again later."""
    job.ai_waits = (job.ai_waits or 0) + 1
    if job.ai_waits > MAX_AI_WAITS:
        _release_desk_item(db, job, GAVE_UP)
        _fail(db, job, GAVE_UP)
        return
    minutes = wait_minutes(job.ai_waits)
    job.status, job.step, job.finished_at = WAITING, None, None
    job.retry_at = _now() + timedelta(minutes=minutes)
    job.error = (
        f"Waiting for the AI (rate-limited). It starts again by itself in about {minutes} min, "
        "once the other stories are done."
    )
    db.commit()


def ai_ready() -> bool:
    """At least one AI provider has a key that isn't resting after a 429 (as far as this process knows)."""
    from app.services.llm.router import get_router

    for p in get_router().providers.values():
        if not p.available():
            continue
        pool = getattr(p, "pool", None)
        if pool is None or not pool.all_resting():
            return True
    return False


def resume_waiting(db: Session, *, force: bool = False) -> int:
    """Start waiting jobs again once every other story has finished and the AI has cooled down.

    Releases at most WORKERS jobs at a time (oldest first); if the AI is still busy they simply wait
    again, a little longer. Returns how many were started."""
    if db.scalar(select(func.count()).select_from(DraftJob).where(DraftJob.status.in_(["queued", "running"]))):
        return 0  # the others go first: "after all ends"
    if not force and not ai_ready():
        return 0
    now = _now()
    due = [
        j for j in db.scalars(
            select(DraftJob).where(DraftJob.status == WAITING, DraftJob.dismissed.is_(False)).order_by(DraftJob.id)
        )
        if j.retry_at is None or _aware(j.retry_at) <= now
    ][:WORKERS]
    for job in due:
        _requeue(job)
    db.commit()
    for job in due:
        start(job.id)
    return len(due)


def start_now(db: Session, job: DraftJob) -> DraftJob:
    """An editor pressed Start now on a waiting job: queue it at once (it may wait again if the AI is still busy)."""
    _requeue(job)
    db.commit()
    start(job.id)
    return job


def cancel_waiting(db: Session, job: DraftJob) -> None:
    """An editor removed a waiting job from the list: it won't start again."""
    msg = "Stopped waiting for the AI (removed from Being written)."
    _release_desk_item(db, job, msg)
    job.status, job.error, job.retry_at, job.finished_at, job.dismissed = "failed", msg, None, _now(), True
    db.commit()


def _requeue(job: DraftJob) -> None:
    job.status, job.step, job.retry_at, job.started_at, job.finished_at = "queued", None, None, None, None
    job.error = None


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt  # SQLite hands back naive datetimes


_resumer_started = False


def start_resumer() -> None:
    """Background loop (one per process) that restarts waiting jobs; see resume_waiting()."""
    global _resumer_started
    if _resumer_started:
        return
    _resumer_started = True

    def loop() -> None:
        while True:
            time.sleep(RESUME_EVERY_S)
            try:
                with session_factory() as db:
                    if n := resume_waiting(db):
                        log.info("Started %s story job(s) again that were waiting for the AI", n)
            except Exception:  # noqa: BLE001 - never let the loop die
                log.exception("Resuming waiting story jobs failed; trying again shortly")

    threading.Thread(target=loop, name="draft-job-resumer", daemon=True).start()


def recover_interrupted(db: Session) -> int:
    """At startup: no thread is working on anything yet, so every unfinished job was interrupted."""
    res = db.execute(
        update(DraftJob)
        .where(DraftJob.status.in_(["queued", "running"]))
        .values(status="failed", step=None, error=INTERRUPTED, finished_at=_now())
    )
    db.commit()
    return res.rowcount or 0


def mark_stale(db: Session) -> None:
    """Safety net for a job whose thread died without ending it (shown as failed, not spinning forever).

    Running: started over STALE_AFTER ago. Queued: a big refresh queues dozens behind two workers, so only
    after QUEUED_STALE_AFTER. Waiting jobs belong to no thread, so they are never stale."""
    now = _now()
    stale = db.scalars(
        select(DraftJob).where(
            ((DraftJob.status == "running") & (func.coalesce(DraftJob.started_at, DraftJob.created_at) < now - STALE_AFTER))
            | ((DraftJob.status == "queued") & (DraftJob.created_at < now - QUEUED_STALE_AFTER))
        )
    ).all()
    for job in stale:
        _fail(db, job, INTERRUPTED)
