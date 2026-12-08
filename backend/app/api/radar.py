"""Scoop Radar: SEC Form D filings and federal SBIR/STTR awards in the region, and drafts written from them."""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.stories import _job_out
from app.auth import require_admin
from app.db import get_db
from app.models import GeneratedArticle, Signal
from app.schemas import DraftJobOut
from app.services import draft_jobs, radar

router = APIRouter(prefix="/api/radar", tags=["radar"], dependencies=[Depends(require_admin)])

Status = Literal["new", "drafted", "dismissed"]


class SignalOut(BaseModel):
    id: int
    kind: str
    company: str
    city: str | None
    state: str | None
    amount: float | None
    amount_text: str | None
    filed_on: date | None
    title: str
    url: str
    is_fund: bool
    is_amendment: bool
    details: dict | None
    matched: list | None
    status: str
    article_id: int | None
    article_status: str | None = None
    created_at: datetime


class RadarList(BaseModel):
    items: list[SignalOut]
    counts: dict[str, int]
    last_check: dict | None
    settings: dict


class CheckIn(BaseModel):
    days: int | None = Field(None, ge=1, le=60)


class SignalPatch(BaseModel):
    status: Status


class SettingsIn(BaseModel):
    states: list[str] = Field(min_length=1, max_length=4)
    awards: bool = True


class WriteIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=radar.MAX_SIGNALS_PER_STORY)
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)


def _out(s: Signal, article_status: str | None = None) -> dict:
    return {**SignalOut.model_validate(s, from_attributes=True).model_dump(), "article_status": article_status}


@router.get("", response_model=RadarList)
def list_signals(
    status: Literal["new", "drafted", "dismissed", "all"] = "new",
    kind: Literal["form_d", "award", "all"] = "all",
    state: str | None = None,
    q: str | None = None,
    funds: bool = False,
    matched_only: bool = False,
    real_estate: bool = False,
    limit: int = 200,
    db: Session = Depends(get_db),
):
    """Newest first. Investment funds and real-estate deals are left out unless asked for (they are rarely news)."""
    base = select(Signal)
    if not funds:
        base = base.where(Signal.is_fund.is_(False))
    if kind != "all":
        base = base.where(Signal.kind == kind)
    if state:
        base = base.where(Signal.state == state.upper())
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        base = base.where(or_(func.lower(Signal.company).like(like), func.lower(Signal.title).like(like)))
    sub = base.subquery()
    counts = {k: v for k, v in db.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all()}
    rows = base
    if status != "all":
        rows = rows.where(Signal.status == status)
    items = list(db.scalars(rows.order_by(Signal.filed_on.desc().nullslast(), Signal.id.desc()).limit(max(1, min(limit, 500)))))
    if matched_only:
        items = [s for s in items if s.matched]
    if not real_estate:  # property deals (apartment buildings, offices) are rarely startup news
        items = [s for s in items if (s.details or {}).get("sector") != "real_estate"]
    art_ids = [s.article_id for s in items if s.article_id]
    statuses = dict(db.execute(select(GeneratedArticle.id, GeneratedArticle.status).where(GeneratedArticle.id.in_(art_ids))).all()) if art_ids else {}
    return {
        "items": [_out(s, statuses.get(s.article_id)) for s in items],
        "counts": {"new": counts.get("new", 0), "drafted": counts.get("drafted", 0), "dismissed": counts.get("dismissed", 0)},
        "last_check": radar.last_check(db),
        "settings": radar.settings(db),
    }


@router.post("/check")
def check_now(body: CheckIn, db: Session = Depends(get_db)):
    """Look for new filings and awards now (about 10-60 seconds)."""
    try:
        return radar.check(db, body.days)
    except radar.RadarError as e:
        raise HTTPException(409, str(e)) from e


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db)):
    try:
        return radar.save_settings(db, body.states, body.awards)
    except radar.RadarError as e:
        raise HTTPException(422, str(e)) from e


@router.patch("/{signal_id}", response_model=SignalOut)
def update_signal(signal_id: int, body: SignalPatch, db: Session = Depends(get_db)):
    s = db.get(Signal, signal_id)
    if s is None:
        raise HTTPException(404, "This record is gone. Refresh the page.")
    s.status = body.status
    db.commit()
    return _out(s)


@router.post("/stories", response_model=DraftJobOut, status_code=202)
def write_story(body: WriteIn, db: Session = Depends(get_db)):
    """Write a news brief from one record, or a roundup from several. Runs in the background (Review queue)."""
    try:
        sigs = radar.load_signals(db, body.ids)
    except radar.RadarError as e:
        raise HTTPException(422, str(e)) from e
    title = sigs[0].title if len(sigs) == 1 else f"Roundup: {sigs[0].company} and {len(sigs) - 1} more"
    job = draft_jobs.create(db, {"signal_ids": [s.id for s in sigs], "tone": body.tone, "note": (body.note or "").strip() or None}, title=title[:800])
    return _job_out(job)
