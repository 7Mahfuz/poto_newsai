import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.api import articles, dashboard, pipeline, settings, sources, stories
from app.auth import check_credentials, create_token
from app.config import get_settings
from app.db import init_db
from app.schemas import LoginIn, TokenOut

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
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
def login(body: LoginIn):
    if not check_credentials(body.email, body.password):
        raise HTTPException(401, "Wrong email or password")
    return TokenOut(token=create_token(body.email), email=body.email)


for module in (sources, articles, stories, pipeline, dashboard, settings):
    app.include_router(module.router)
