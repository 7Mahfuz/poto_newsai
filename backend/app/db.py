from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


# Fail fast when the database is unreachable (the UI then shows an error instead of hanging).
engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    pool_timeout=10,
    connect_args={"connect_timeout": 5},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


BASELINE_REVISION = "0001_baseline"
MIGRATION_LOCK_KEY = 0x4D696772  # "Migr": the API and a worker starting together migrate one at a time


def alembic_config():
    from pathlib import Path

    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    return cfg


def run_migrations(target_engine=None) -> None:
    """Bring the schema up to date with Alembic.

    A database created before migrations existed (tables made by create_all, no alembic_version table)
    is stamped at the baseline first: its tables already match it, so nothing is dropped or re-created."""
    from alembic import command
    from sqlalchemy import inspect

    eng = target_engine or engine
    cfg = alembic_config()
    with eng.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        tables = set(inspect(conn).get_table_names())
        cfg.attributes["connection"] = conn
        if "alembic_version" not in tables and "sources" in tables:
            command.stamp(cfg, BASELINE_REVISION)
        command.upgrade(cfg, "head")


def init_db() -> None:
    """Migrate the schema and seed the default prompts."""
    from app.services.prompts_store import seed_defaults

    run_migrations()
    with SessionLocal() as db:
        seed_defaults(db)
