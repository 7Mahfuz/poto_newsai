"""Migrations must produce exactly the schema the models describe, and adopt pre-migration databases."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from app import models  # noqa: F401
from app.db import Base, run_migrations


def _schema_diff(engine) -> list:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": False})
        # SQLite reflects pgvector columns as an unknown type, so types are compared on Postgres only
        # (see test_generate_db.py); here we check tables, columns, nullability, indexes and keys.
        return compare_metadata(ctx, Base.metadata)


def test_fresh_database_migrates_to_the_models_schema():
    engine = create_engine("sqlite://")
    run_migrations(engine)
    assert _schema_diff(engine) == []
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0015_maryland_medtech"


def test_pre_migration_database_is_adopted_not_recreated():
    """Simulate a DB built by the old create_all(): baseline tables + data, no alembic_version."""
    from alembic import command

    from app.db import alembic_config

    engine = create_engine("sqlite://")
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0001_baseline")
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(
            text("INSERT INTO story_clusters (id, title, status, first_seen, updated_at) VALUES (1, 'Kept', 'ready', '2026-11-01', '2026-11-01')")
        )

    run_migrations(engine)

    cols = {c["name"] for c in inspect(engine).get_columns("story_clusters")}
    assert {"generation_attempts", "last_error"} <= cols
    with engine.connect() as conn:
        row = conn.execute(text("SELECT title, generation_attempts FROM story_clusters WHERE id = 1")).one()
    assert tuple(row) == ("Kept", 0)  # existing rows survive and get the column default
    assert _schema_diff(engine) == []


def test_medtech_tables_made_before_the_deploy():
    """The tables made early leave the version number alone (the version online still starts); the deploy accepts them."""
    from alembic import command

    from app.db import alembic_config
    from scripts.medtech_copy import create_tables

    engine = create_engine("sqlite://")
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0014_claude_usage")
        create_tables(conn)
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0014_claude_usage"
    run_migrations(engine)
    assert _schema_diff(engine) == []


def test_running_migrations_twice_is_a_no_op():
    engine = create_engine("sqlite://")
    run_migrations(engine)
    run_migrations(engine)
    assert _schema_diff(engine) == []
