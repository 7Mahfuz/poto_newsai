"""Shared fixtures: an API client backed by an in-memory SQLite database.

SQLite accepts the pgvector column type name and enforces ON DELETE CASCADE once foreign keys are
switched on, so API behaviour can be tested without Postgres.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture(scope="session")
def _spare_database():
    from app import models  # noqa: F401  (registers tables)
    from app.db import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _never_the_real_database(_spare_database):
    """Code that opens its own session (background threads, the pipeline) gets an empty database, never the one in
    .env: with automatic news on, a test once started a real run there."""
    from app.db import SessionLocal, engine

    @event.listens_for(engine, "do_connect")
    def _refuse(*_):
        raise RuntimeError("A test tried to open the real database")

    SessionLocal.configure(bind=_spare_database)
    yield  # stays that way: a leftover background thread must not reach the real one either


@pytest.fixture
def sqlite_session_factory():
    from app import models  # noqa: F401  (registers tables)
    from app.db import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk_on(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def db(sqlite_session_factory):
    with sqlite_session_factory() as session:
        yield session


@pytest.fixture
def api(sqlite_session_factory):
    """TestClient with auth bypassed and get_db pointed at SQLite. Lifespan (init_db) is not run."""
    from app.auth import MASTER, CurrentUser, current_user, require_user
    from app.db import get_db
    from app.main import app

    def _db():
        with sqlite_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[require_user] = lambda: "admin@test"
    app.dependency_overrides[current_user] = lambda: CurrentUser("admin@test", MASTER, name="Admin")
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_claude_key(monkeypatch):
    """Tests never call the paid Claude API (a key may be in the local .env): tests of it set a key and a fake client."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")


@pytest.fixture(autouse=True)
def _no_emails(monkeypatch):
    """Tests never send an email (a Resend key may be in the local .env)."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "resend_api_key", "")


@pytest.fixture(autouse=True)
def _no_wordpress(monkeypatch):
    """Tests never send a story to the real website (a key may be in the local .env)."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "wordpress_ai_key", "")


@pytest.fixture(autouse=True)
def _no_saved_provider_choices(monkeypatch):
    """The AI order and web searches saved in Settings are read from the database; tests start with none saved
    (and never reach the real database through the cache)."""
    from app.services import provider_prefs

    monkeypatch.setattr(provider_prefs, "_read_db", lambda: {})
    provider_prefs.forget()
    yield
    provider_prefs.forget()


@pytest.fixture(autouse=True)
def _no_live_story_checks(monkeypatch):
    """The social posts' same-story AI check and Bing News lookup never reach the network in tests; tests of
    them switch them back on with fakes."""
    from app.config import get_settings
    from app.services import social_posts

    monkeypatch.setattr(social_posts, "ai_same_story", lambda *a, **k: (None, ""))
    monkeypatch.setattr(social_posts, "ai_linked_role", lambda *a, **k: (None, ""))
    # LinkedIn short links lead nowhere, and Apify reads nothing, unless a test says otherwise.
    from app.services.fetch import apify_reader

    monkeypatch.setattr(social_posts, "resolve_short", lambda url, http: None)
    monkeypatch.setattr(apify_reader, "read", lambda urls, per_run=8: ({}, None))
    monkeypatch.setattr(apify_reader, "fetch", lambda urls, per_run=8: ({}, None))
    monkeypatch.setattr(apify_reader, "fetch_page", lambda url: None)
    # A LinkedIn post's public page (people it names, for posts stored before they were kept): not read in tests.
    from app.services.fetch import linkedin_profiles

    monkeypatch.setattr(linkedin_profiles, "from_public_page", lambda url: [])
    s = get_settings()
    monkeypatch.setattr(s, "desk_web_search", False)
    monkeypatch.setattr(s, "desk_coverage_search", False)  # tests that want it switch it on
    # Only Bing News (whose RSS read tests fake through fetch_source) may search; the rest would go online.
    for name, off in (("duckduckgo_enabled", False), ("ddgs_enabled", False), ("searxng_url", ""),
                      ("brave_api_key", ""), ("tavily_api_key", ""), ("exa_api_key", ""), ("apify_google_enabled", False)):
        monkeypatch.setattr(s, name, off)
