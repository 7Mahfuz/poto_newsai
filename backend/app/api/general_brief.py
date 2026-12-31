"""Regional brief: General News in the client's report format (services/general_brief.py)."""

from __future__ import annotations

import threading
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import require_user
from app.db import get_db
from app.services import daily_desk
from app.services import general_brief as svc

router = APIRouter(prefix="/api/general/brief", tags=["general-brief"], dependencies=[Depends(require_user)])


class BriefIn(BaseModel):
    date_from: date
    date_to: date


def _out(state: dict | None) -> dict | None:
    if state is None:
        return None
    if state.get("status") == "running" and not state.get("finished_at"):
        from datetime import datetime

        if svc._now() - datetime.fromisoformat(state["started_at"]) >= svc.STUCK:
            state = {**state, "status": "failed", "step": None, "error": "It stopped before it was finished (the server restarted). Prepare it again."}
    return {k: v for k, v in state.items() if k != "covered"}


def _thread() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        svc.run(db)


@router.get("")
def get_brief(db: Session = Depends(get_db)):
    """The last brief and, while a new one is prepared, its progress (null if none was ever made)."""
    return _out(svc.state(db))


@router.post("", status_code=202)
def start_brief(body: BriefIn, db: Session = Depends(get_db)):
    """Read the General News sources and prepare a brief for these days (Eastern time). Runs in the background."""
    date_from, date_to = sorted((body.date_from, body.date_to))
    today = daily_desk.eastern_day(daily_desk._now())
    if date_from > today:
        raise HTTPException(422, "Those days haven't happened yet. Pick today or earlier.")
    if (date_to - date_from).days >= svc.MAX_DAYS:
        raise HTTPException(422, f"Pick at most {svc.MAX_DAYS} days.")
    try:
        state = svc.begin(db, date_from, min(date_to, today))
    except svc.BriefBusy as e:
        raise HTTPException(409, str(e)) from e
    threading.Thread(target=_thread, daemon=True).start()
    return _out(state)


@router.get("/docx")
def download(db: Session = Depends(get_db)):
    brief = (svc.state(db) or {}).get("brief")
    if not brief:
        raise HTTPException(404, "There is no brief yet. Prepare one first.")
    return Response(svc.docx(brief), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="potomac24-brief-{brief["date_to"]}.docx"'})
