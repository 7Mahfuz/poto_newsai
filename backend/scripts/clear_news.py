"""Clear the collected news and drafts so the newsroom starts empty. A backup file is always written first.

    python -m scripts.clear_news                              # says what it would delete, changes nothing
    python -m scripts.clear_news --write                      # backs up, then deletes (Potomac24, General and Maryland MedTech news)
    python -m scripts.clear_news --stream p24 --write         # only Potomac24 News
    python -m scripts.clear_news --published --write          # approved and published stories too
    python -m scripts.clear_news --restore FILE --write       # puts a backup back

Deleted: drafts (and rejected ones), the news items found on the Daily Desks, the source pages behind them, and the
writing jobs. Kept: approved and published stories with their sources, stories written from a workspace's own files
stay listed there as jobs, and everything that isn't news: organizations, Maryland MedTech, Funding & Pitch, Scoop
Radar, Ecosystem, recordings, settings, and the pictures (a story already sent to potomac24.com may still show one).

It uses DATABASE_URL, works in one transaction, and refuses while stories are being written. Backups hold unpublished
drafts: they go to Assets/private, which git ignores.
"""

import argparse
import gzip
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import DateTime, delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.models import DeskItem, DraftJob, GeneratedArticle, GeneratedArticleSource, PipelineRun, RawArticle, Signal, StoryCluster, WorkspaceMessage, as_utc

BACKUPS = Path(__file__).resolve().parents[2] / "Assets" / "private"
STREAMS = ("p24", "general", "medtech")
KEEP = ("approved", "published")
TABLES = (StoryCluster, RawArticle, GeneratedArticle, GeneratedArticleSource, DeskItem, DraftJob)  # parents first
POINTERS = (Signal, WorkspaceMessage)  # rows that stay, but forget the deleted draft
CHUNK = 400


def _chunks(ids):
    ids = sorted(ids)
    for n in range(0, len(ids), CHUNK):
        yield ids[n : n + CHUNK]


def busy(db: Session) -> str | None:
    """Why clearing must wait, or None."""
    if n := db.scalar(select(func.count()).select_from(DraftJob).where(DraftJob.status.in_(("queued", "running", "waiting")))):
        return f"{n} stories are being written right now."
    run = db.scalar(select(PipelineRun).where(PipelineRun.status == "running").order_by(PipelineRun.id.desc()).limit(1))
    if run is not None and datetime.now(timezone.utc) - as_utc(run.started_at) < timedelta(minutes=45):
        return "A news check is running right now."
    return None


def plan(db: Session, streams=STREAMS, published: bool = False) -> dict[str, set]:
    """{table name: ids to delete}."""
    everything = set(streams) == set(STREAMS)
    articles = {i for i, stream, status in db.execute(select(GeneratedArticle.id, GeneratedArticle.stream, GeneratedArticle.status))
                if stream in streams and (published or status not in KEEP)}

    links = db.execute(select(GeneratedArticleSource.generated_article_id, GeneratedArticleSource.raw_article_id)).all()
    kept_raw = {r for a, r in links if a not in articles}
    raw = {r for a, r in links if a in articles} - kept_raw
    if everything:  # pages read but never used in a story
        raw |= set(db.scalars(select(RawArticle.id))) - kept_raw

    rows = db.execute(select(DeskItem.id, DeskItem.stream, DeskItem.article_id, DeskItem.extra)).all()
    # The news behind a kept story stays (with what was merged into it), or it would be found and written again.
    keep = {i for i, _, art, _ in rows if art is not None and art not in articles}
    keep |= {i for i, _, _, extra in rows if (extra or {}).get("merged_into") in keep}
    desk = {i for i, stream, _, _ in rows if stream in streams} - keep

    jobs = set()
    for i, art, workspace, request in db.execute(select(DraftJob.id, DraftJob.article_id, DraftJob.workspace_id, DraftJob.request)):
        item = (request or {}).get("desk_item_id")
        mine = art in articles or item in desk or (everything and art is None and item not in keep)
        if workspace is None and mine:
            jobs.add(i)

    clusters = set()
    if everything:
        used = set(db.scalars(select(GeneratedArticle.cluster_id).where(GeneratedArticle.cluster_id.is_not(None), GeneratedArticle.id.not_in(articles or {0}))))
        used |= set(db.scalars(select(RawArticle.cluster_id).where(RawArticle.cluster_id.is_not(None), RawArticle.id.not_in(raw or {0}))))
        clusters = set(db.scalars(select(StoryCluster.id))) - used
    return {"story_clusters": clusters, "raw_articles": raw, "generated_articles": articles, "desk_items": desk, "draft_jobs": jobs}


def _plain(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if v is not None and hasattr(v, "tolist"):  # a vector
        return v.tolist()
    return v


def _rows(db: Session, model, ids) -> list[dict]:
    t = model.__table__
    key = t.c.generated_article_id if model is GeneratedArticleSource else t.c.id
    return [{k: _plain(v) for k, v in r._mapping.items()} for part in _chunks(ids) for r in db.execute(select(t).where(key.in_(part)))]


def backup(db: Session, ids: dict[str, set], path: Path) -> dict[str, int]:
    """Write every row that will go, then read the file back and check it."""
    data = {}
    for m in TABLES:
        name = m.__tablename__
        data[name] = _rows(db, m, ids["generated_articles"] if m is GeneratedArticleSource else ids[name])
    data["pointers"] = {
        m.__tablename__: [list(r) for part in _chunks(ids["generated_articles"]) for r in db.execute(select(m.id, m.article_id).where(m.article_id.in_(part)))]
        for m in POINTERS
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "xt", encoding="utf-8") as f:  # x: never over an older backup
        json.dump(data, f, ensure_ascii=False)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        again = json.load(f)
    for name, want in ids.items():
        if {r["id"] for r in again[name]} != want:
            raise SystemExit(f"The backup of {name} isn't complete. Nothing was deleted.")
    return {name: len(again[name]) for name in (m.__tablename__ for m in TABLES)}


def clear(db: Session, ids: dict[str, set]) -> dict[str, int]:
    """Delete the planned rows (the caller commits)."""
    for part in _chunks(ids["generated_articles"]):
        for m in POINTERS:
            db.execute(update(m).where(m.article_id.in_(part)).values(article_id=None))
        db.execute(delete(GeneratedArticleSource).where(GeneratedArticleSource.generated_article_id.in_(part)))
    out = {}
    for m in (DraftJob, DeskItem, GeneratedArticle, RawArticle, StoryCluster):
        name = m.__tablename__
        out[name] = sum(db.execute(delete(m).where(m.id.in_(part)).execution_options(synchronize_session=False)).rowcount for part in _chunks(ids[name]))
        if out[name] != len(ids[name]):
            raise SystemExit(f"Expected to delete {len(ids[name])} rows from {name}, got {out[name]}. Nothing was changed.")
    return out


def restore(db: Session, path: Path) -> dict[str, int]:
    """Put a backup back (the caller commits). News found again since then stays; its older copy is skipped."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    raw_now = dict(db.execute(select(RawArticle.url, RawArticle.id)).all())
    same_page: dict[int, int] = {}
    out = {}
    for m in TABLES:
        t, name = m.__table__, m.__tablename__
        times = [c.name for c in t.columns if isinstance(c.type, DateTime)]
        rows = data[name]
        if m is RawArticle:
            same_page = {r["id"]: raw_now[r["url"]] for r in rows if r["url"] in raw_now}
            rows = [r for r in rows if r["id"] not in same_page]
        elif m is DeskItem:
            have = set(db.scalars(select(DeskItem.url)))
            rows = [r for r in rows if r["url"] not in have]
        elif m is GeneratedArticleSource:
            pairs = {(r["generated_article_id"], same_page.get(r["raw_article_id"], r["raw_article_id"])) for r in rows}
            rows = [{"generated_article_id": a, "raw_article_id": r} for a, r in sorted(pairs)]
        if m is not GeneratedArticleSource:
            have_ids = set(db.scalars(select(t.c.id)))
            rows = [r for r in rows if r["id"] not in have_ids]
        for r in rows:
            for c in times:
                r[c] = datetime.fromisoformat(r[c]) if r[c] else None
        for n in range(0, len(rows), CHUNK):
            db.execute(insert(t), rows[n : n + CHUNK])
        out[name] = len(rows)
    for m in POINTERS:
        for i, art in data["pointers"][m.__tablename__]:
            db.execute(update(m).where(m.id == i, m.article_id.is_(None)).values(article_id=art))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stream", choices=(*STREAMS, "all"), default="all")
    ap.add_argument("--published", action="store_true", help="also delete approved and published stories")
    ap.add_argument("--restore", type=Path, metavar="FILE", help="put this backup back instead of deleting")
    ap.add_argument("--write", action="store_true", help="really do it (otherwise only a rehearsal, rolled back)")
    args = ap.parse_args()
    from app.db import engine

    with Session(engine) as db:
        print(f"Database: {engine.url.host or engine.url.database}")
        if args.restore:
            print("Put back:", restore(db, args.restore))
        else:
            if why := busy(db):
                sys.exit(f"{why} Try again when that is done. Nothing was changed.")
            ids = plan(db, STREAMS if args.stream == "all" else (args.stream,), args.published)
            if args.write:
                path = BACKUPS / f"news-backup-{datetime.now():%Y-%m-%d-%H%M%S}.json.gz"
                print("Backed up:", backup(db, ids, path), "->", path)
            print("Deleted:" if args.write else "Would delete:", clear(db, ids))
        if args.write:
            db.commit()
            print("Done.")
        else:
            db.rollback()
            print("Rehearsal only, nothing changed. Add --write to do it.")


if __name__ == "__main__":
    main()
