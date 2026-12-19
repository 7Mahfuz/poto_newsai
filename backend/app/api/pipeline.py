"""Pipeline runs + "Run now".

Run now: if GITHUB_TOKEN/GITHUB_REPO are set, dispatch the GitHub Actions workflow (the API host
may sleep on free tiers). Otherwise run in a background thread inside the API process (local dev).
External schedulers can POST /api/pipeline/trigger with header X-Trigger-Token.
"""

import hmac
import threading

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import PipelineRun
from app.schemas import RunOut
from app.services.pipeline import AUTO_OFF, AlreadyRunning, auto_allowed, execute, start_run

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


def _dispatch_github() -> dict:
    s = get_settings()
    r = httpx.post(
        f"https://api.github.com/repos/{s.github_repo}/actions/workflows/{s.github_workflow}/dispatches",
        headers={
            "Authorization": f"Bearer {s.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        json={"ref": s.github_ref, "inputs": {"force": "true"}},
        timeout=20,
    )
    if r.status_code >= 300:
        raise HTTPException(502, f"GitHub dispatch failed: {r.status_code} {r.text[:200]}")
    return {"mode": "github", "message": "GitHub Actions workflow dispatched. The run appears here once the runner starts (~30s)."}


def _start_local(trigger: str, force: bool) -> dict:
    with SessionLocal() as db:
        try:
            run = start_run(db, trigger)
        except AlreadyRunning as e:
            raise HTTPException(409, str(e)) from e
    threading.Thread(target=execute, args=(run.id,), kwargs={"force_fetch": force}, daemon=True).start()
    return {"mode": "local", "run_id": run.id, "message": f"Run #{run.id} started"}


@router.post("/run", dependencies=[Depends(require_admin)])
def run_now(force: bool = True):
    s = get_settings()
    if s.github_token and s.github_repo:
        return _dispatch_github()
    return _start_local("manual", force)


@router.post("/trigger")
def external_trigger(x_trigger_token: str = Header("")):
    s = get_settings()
    if not s.pipeline_trigger_token or not hmac.compare_digest(x_trigger_token, s.pipeline_trigger_token):
        raise HTTPException(401, "Bad trigger token")
    if not auto_allowed("api"):
        return {"mode": "skipped", "message": AUTO_OFF}
    return _start_local("api", False)


@router.get("/runs", response_model=list[RunOut], dependencies=[Depends(require_admin)])
def list_runs(limit: int = 30, db: Session = Depends(get_db)):
    return db.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(min(limit, 200))).all()


@router.get("/runs/{run_id}", response_model=RunOut, dependencies=[Depends(require_admin)])
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(PipelineRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run
