"""Ecosystem Map: the network of companies, people, investors, programs and agencies, and "Ask the ecosystem"."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.services import ecosystem as svc
from app.services.llm.router import LLMError

router = APIRouter(prefix="/api/ecosystem", tags=["ecosystem"], dependencies=[Depends(require_admin)])


class BuildIn(BaseModel):
    count: int = Field(svc.DEFAULT_BATCH, ge=1, le=svc.MAX_BATCH)
    skip_events: bool = True


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class EntityPatch(BaseModel):
    name: str | None = Field(None, max_length=300)
    kind: str | None = None
    description: str | None = Field(None, max_length=500)
    hidden: bool | None = None


class MergeIn(BaseModel):
    into_id: int


@router.get("/graph")
def get_graph(kinds: str | None = None, q: str | None = None, limit: int = 220, min_mentions: int = 1, db: Session = Depends(get_db)):
    wanted = [k for k in (kinds or "").split(",") if k in svc.KINDS] or None
    return svc.graph(db, kinds=wanted, q=q, limit=limit, min_mentions=max(1, min_mentions))


@router.get("/status")
def get_status(db: Session = Depends(get_db)):
    return svc.status(db)


@router.post("/build", status_code=202)
def build(body: BuildIn, db: Session = Depends(get_db)):
    """Read the next stories into the map (in the background) and add new filings, listings and workspaces."""
    try:
        return svc.start_build(db, body.count, body.skip_events)
    except svc.MapError as e:
        raise HTTPException(409, str(e)) from e
    except SQLAlchemyError as e:
        raise HTTPException(503, "The database was busy (a story is being saved). Press Read more stories again in a moment.") from e


@router.get("/search")
def search(q: str, db: Session = Depends(get_db)):
    return svc.search(db, q) if q.strip() else []


@router.get("/entities/{entity_id}")
def entity(entity_id: int, db: Session = Depends(get_db)):
    try:
        return svc.detail(db, entity_id)
    except svc.MapError as e:
        raise HTTPException(404, str(e)) from e


@router.patch("/entities/{entity_id}")
def update_entity(entity_id: int, body: EntityPatch, db: Session = Depends(get_db)):
    try:
        e = svc.update(db, entity_id, **body.model_dump(exclude_unset=True))
    except svc.MapError as e:
        raise HTTPException(409, str(e)) from e
    return svc.detail(db, e.id)


@router.post("/entities/{entity_id}/merge")
def merge_entity(entity_id: int, body: MergeIn, db: Session = Depends(get_db)):
    try:
        e = svc.merge(db, entity_id, body.into_id)
    except svc.MapError as e:
        raise HTTPException(409, str(e)) from e
    return svc.detail(db, e.id)


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db)):
    try:
        return svc.ask(db, body.question)
    except svc.MapError as e:
        raise HTTPException(422, str(e)) from e
    except LLMError as e:
        raise HTTPException(503, str(e)) from e
