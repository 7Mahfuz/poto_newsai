"""Funding programs, pitch competitions and events: list, add (from a link or by hand), edit, review, search, and write
a news draft (one card, or a roundup of several) that goes to the Review queue."""

from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.stories import _job_out
from app.auth import require_admin
from app.db import get_db
from app.models import Opportunity
from app.schemas import DraftJobOut
from app.services import draft_jobs
from app.services import opportunities as svc
from app.services import opportunity_story
from app.services.fetch.http import is_public_http_url
from app.services.llm.router import LLMError

router = APIRouter(prefix="/api/opportunities", tags=["opportunities"], dependencies=[Depends(require_admin)])

Kind = Literal["funding", "pitch", "event"]
Status = Literal["review", "approved", "hidden"]


def _url(v: str | None) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    if not is_public_http_url(v):
        raise ValueError("Use a full web address starting with http:// or https://")
    return v


class OpportunityFields(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    organizer: str | None = Field(None, max_length=200)
    summary: str | None = Field(None, max_length=1200)
    details: str | None = Field(None, max_length=2500)
    eligibility: str | None = Field(None, max_length=1500)
    amount: str | None = Field(None, max_length=120)
    deadline: date | None = None
    event_date: date | None = None
    event_time: str | None = Field(None, max_length=60)
    location: str | None = Field(None, max_length=200)
    region: str | None = Field(None, max_length=40)
    apply_url: str | None = Field(None, max_length=1500)
    source_url: str | None = Field(None, max_length=1500)
    image_url: str | None = Field(None, max_length=1500)
    image_credit: str | None = Field(None, max_length=300)

    @field_validator("apply_url", "source_url", "image_url")
    @classmethod
    def _links(cls, v):
        return _url(v)

    @field_validator("title", "organizer", "summary", "details", "eligibility", "amount", "event_time", "location", "region", "image_credit")
    @classmethod
    def _strip(cls, v):
        if v is None:
            return None
        v = v.strip()
        return v or None


class OpportunityIn(OpportunityFields):
    kind: Kind
    status: Status = "approved"
    found_via: Literal["link", "manual"] = "manual"
    ai_model: str | None = Field(None, max_length=120)


class OpportunityPatch(BaseModel):
    """Any subset of the fields. Send null to clear a field."""

    kind: Kind | None = None
    status: Status | None = None
    title: str | None = Field(None, min_length=1, max_length=300)
    organizer: str | None = Field(None, max_length=200)
    summary: str | None = Field(None, max_length=1200)
    details: str | None = Field(None, max_length=2500)
    eligibility: str | None = Field(None, max_length=1500)
    amount: str | None = Field(None, max_length=120)
    deadline: date | None = None
    event_date: date | None = None
    event_time: str | None = Field(None, max_length=60)
    location: str | None = Field(None, max_length=200)
    region: str | None = Field(None, max_length=40)
    apply_url: str | None = Field(None, max_length=1500)
    source_url: str | None = Field(None, max_length=1500)
    image_url: str | None = Field(None, max_length=1500)
    image_credit: str | None = Field(None, max_length=300)

    @field_validator("apply_url", "source_url", "image_url")
    @classmethod
    def _links(cls, v):
        return _url(v)


class CardStory(BaseModel):
    id: int
    headline: str
    status: str


class OpportunityOut(BaseModel):
    id: int
    kind: str
    status: str
    title: str
    organizer: str | None
    summary: str | None
    details: str | None
    eligibility: str | None
    amount: str | None
    deadline: date | None
    event_date: date | None
    event_time: str | None = None
    location: str | None
    region: str | None
    apply_url: str | None
    source_url: str | None
    image_url: str | None
    image_credit: str | None
    found_via: str
    closes_on: date | None
    is_closed: bool
    stories: list[CardStory] = []  # drafts already written from this card, newest first
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v


class OpportunityList(BaseModel):
    items: list[OpportunityOut]
    counts: dict[str, int]


class PreviewIn(BaseModel):
    url: str = Field(max_length=1500)
    kind: Kind | None = None

    @field_validator("url")
    @classmethod
    def _link(cls, v):
        v = _url(v)
        if not v:
            raise ValueError("Paste a link first.")
        return v


class ApplyLink(BaseModel):
    text: str
    url: str


class PreviewOut(BaseModel):
    kind: str
    title: str
    organizer: str | None
    summary: str | None
    details: str | None
    eligibility: str | None
    amount: str | None
    deadline: date | None
    event_date: date | None
    event_time: str | None = None
    location: str | None
    region: str | None
    apply_url: str | None
    source_url: str
    image_url: str | None
    image_credit: str | None
    is_opportunity: bool
    reason: str | None
    ai_model: str | None
    apply_links: list[ApplyLink]
    already_saved_id: int | None = None


class WriteStoryIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=opportunity_story.MAX_CARDS)
    tone: Literal["neutral", "explanatory", "brief", "detailed"] = "neutral"
    note: str | None = Field(None, max_length=500)


class DiscoverIn(BaseModel):
    kind: Kind


class DiscoverOut(BaseModel):
    kind: str
    checked: int
    added: list[OpportunityOut]
    from_listings: int = 0  # events found on event listings (Meetup, Eventbrite, organizations' calendars)
    not_opportunities: int
    closed: int
    already_known: int
    waiting: int
    errors: list[str]


def _out(o: Opportunity, today: date | None = None, stories: list[dict] | None = None) -> dict:
    data = {c: getattr(o, c) for c in OpportunityOut.model_fields if hasattr(o, c)}
    data["closes_on"] = svc.closes_on(o)
    data["is_closed"] = svc.is_closed(o, today)
    data["stories"] = stories or []
    return data


def _sort_key(o: Opportunity, today: date):
    """Open ones first, soonest closing first (no date last); then closed ones, most recently closed first."""
    day = svc.closes_on(o)
    if svc.is_closed(o, today):
        return (1, -(day.toordinal() if day else 0), -o.id)
    return (0, day.toordinal() if day else 10**7, -o.id)


def _get(db: Session, opportunity_id: int) -> Opportunity:
    o = db.get(Opportunity, opportunity_id)
    if o is None:
        raise HTTPException(404, "That opportunity was deleted or doesn't exist.")
    return o


def _existing(db: Session, source_url: str | None) -> Opportunity | None:
    if not source_url:
        return None
    return db.scalar(select(Opportunity).where(Opportunity.source_url == source_url).limit(1))


@router.get("", response_model=OpportunityList)
def list_opportunities(kind: Kind, db: Session = Depends(get_db)):
    today = date.today()
    rows = list(db.scalars(select(Opportunity).where(Opportunity.kind == kind)))
    counts = {s: 0 for s in svc.STATUSES}
    for o in rows:
        counts[o.status] = counts.get(o.status, 0) + 1
    rows.sort(key=lambda o: _sort_key(o, today))
    stories = opportunity_story.stories_by_card(db, [o.id for o in rows])
    return {"items": [_out(o, today, stories.get(o.id)) for o in rows], "counts": counts}


@router.post("/preview", response_model=PreviewOut)
def preview(body: PreviewIn, db: Session = Depends(get_db)):
    existing = _existing(db, body.url)
    try:
        data = svc.preview_from_link(db, body.url, body.kind)
    except svc.PageUnreadable as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(503, "The AI is busy or unavailable right now. Try again in a minute, or fill in the details by hand.") from e
    data["already_saved_id"] = existing.id if existing else None
    return data


@router.post("", response_model=OpportunityOut, status_code=201)
def create(body: OpportunityIn, db: Session = Depends(get_db)):
    if (dup := _existing(db, body.source_url)) is not None:
        raise HTTPException(409, f"This link is already saved as “{dup.title}”. Edit that one instead.")
    o = Opportunity(**body.model_dump())
    db.add(o)
    try:
        db.commit()
    except IntegrityError as e:  # two saves of the same link at once
        db.rollback()
        raise HTTPException(409, "This link is already saved. Refresh the page to see it.") from e
    return _out(o)


@router.patch("/{opportunity_id}", response_model=OpportunityOut)
def update(opportunity_id: int, body: OpportunityPatch, db: Session = Depends(get_db)):
    o = _get(db, opportunity_id)
    changes = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in body.model_dump(exclude_unset=True).items()}
    if "title" in changes and not changes["title"]:
        raise HTTPException(422, "The name can't be empty.")
    if changes.get("source_url") and (dup := _existing(db, changes["source_url"])) is not None and dup.id != o.id:
        raise HTTPException(409, f"That link is already saved as “{dup.title}”.")
    for k, v in changes.items():
        if k in ("kind", "status") and v is None:
            continue  # these can't be cleared
        setattr(o, k, v)
    db.commit()
    return _out(o)


@router.delete("/{opportunity_id}", status_code=204)
def delete(opportunity_id: int, db: Session = Depends(get_db)):
    o = _get(db, opportunity_id)
    if o.source_url:
        # Remember the link, so a later search doesn't bring the deleted one back.
        svc.remember_seen(db, [o.source_url])
    db.delete(o)
    db.commit()


@router.post("/discover", response_model=DiscoverOut)
def discover(body: DiscoverIn, db: Session = Depends(get_db)):
    try:
        result = svc.discover(db, body.kind)
    except LLMError as e:
        raise HTTPException(503, "The AI is busy or unavailable right now, so nothing was checked. Try again in a few minutes.") from e
    today = date.today()
    return {**result, "added": [_out(o, today) for o in result["added"]]}


@router.post("/write-story", response_model=DraftJobOut, status_code=202)
def write_story(body: WriteStoryIn, db: Session = Depends(get_db)):
    """Start writing a news draft from Live cards: one card makes a story about it, several make a roundup.
    Returns at once; the draft is written in the background and lands in the Review queue."""
    try:
        cards = opportunity_story.load_cards(db, body.ids)
    except opportunity_story.StoryError as e:
        raise HTTPException(422, str(e)) from e
    title = cards[0].title if len(cards) == 1 else f"Roundup: {cards[0].title}"
    job = draft_jobs.create(
        db, {"opportunity_ids": [o.id for o in cards], "tone": body.tone, "note": (body.note or "").strip() or None}, title=title[:800]
    )
    return _job_out(job)
