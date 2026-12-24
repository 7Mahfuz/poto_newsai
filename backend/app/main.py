import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import articles, dashboard, desk, ecosystem, inbox, letschat, live, magazine, medtech, opportunities, pipeline, radar, recordings, settings, sources, stories, transcripts, workspaces
from app.auth import check_credentials, client_key, create_token, insecure_settings, login_throttle
from app.config import get_settings
from app.db import init_db
from app.schemas import LoginIn, TokenOut

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


log = logging.getLogger("newsai")


@asynccontextmanager
async def lifespan(_: FastAPI):
    problems = insecure_settings()
    if problems and get_settings().is_production:
        # Fail the deploy loudly instead of serving an admin panel anyone can log into.
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    for p in problems:
        log.warning("Insecure setting (fine for local dev, never in production): %s", p)
    init_db()
    from app.db import SessionLocal
    from app.services.draft_jobs import recover_interrupted, start_resumer

    with SessionLocal() as db:
        if n := recover_interrupted(db):
            log.warning("Marked %s interrupted story-writing job(s) as failed", n)
    start_resumer()  # stories waiting for the AI (rate-limited) start again by themselves, also after a restart
    with SessionLocal() as db:
        from app.services import inbox as inbox_svc

        if n := inbox_svc.recover(db):
            log.info("Carrying on with %s inbox recording(s) left from before the restart", n)
    if inbox_svc.start_auto_check():
        log.info("Recordings inbox: checking Drive / email every hour")
    if get_settings().radar_auto_check:
        from app.services import radar as radar_svc

        radar_svc.start_auto_check()
        log.info("Scoop Radar: checking SEC filings and federal awards every 3 hours")
    from app.services import daily_desk

    with SessionLocal() as db:
        if not daily_desk.auto_news_enabled(db) and (n := daily_desk.park_queued(db)):
            log.info("Automatic news is off: %s item(s) waiting for an hourly run are listed with Write draft instead", n)
    if get_settings().pipeline_auto_run:
        from app.services import pipeline as pipeline_svc

        pipeline_svc.start_auto_run()
        log.info("News: checking for new news every %s minutes while the server is up and Automatic news is on",
                 get_settings().pipeline_auto_run_minutes)
    from app.services import keep_awake

    if url := keep_awake.start():
        log.info("Keep-awake: pinging %s every %s minutes", url, get_settings().keep_awake_minutes)
    yield


app = FastAPI(title="NewsAI", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/auth/login", response_model=TokenOut)
def login(body: LoginIn, request: Request):
    key = client_key(request)
    wait = login_throttle.retry_after(key)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(
            429,
            f"Too many failed sign-in attempts. Try again in about {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(wait)},
        )
    if not check_credentials(body.email, body.password):
        login_throttle.failed(key)
        raise HTTPException(401, "Wrong email or password")
    login_throttle.succeeded(key)
    return TokenOut(token=create_token(body.email), email=body.email)


for module in (sources, articles, stories, pipeline, dashboard, settings, transcripts, recordings, opportunities, magazine, workspaces, inbox, radar, ecosystem, medtech, live, desk, letschat):
    app.include_router(module.router)
app.include_router(transcripts.public)
app.include_router(inbox.public)
