"""Integration test: cluster -> AI draft against the real Postgres, with a fake LLM.

Runs only when TEST_DATABASE_URL is set (a throwaway Postgres + pgvector, e.g. the docker compose db
with a separate `newsai_test` database). Skipped otherwise, so it never touches DATABASE_URL.
"""

import json
import uuid

import pytest
from sqlalchemy import text

from app.services.llm.router import LLMRouter

SRC_A = (
    "WASHINGTON - The Senate voted 52 to 48 on Tuesday to approve a stopgap funding bill that keeps the federal "
    "government open through January 30, ending weeks of uncertainty for federal workers. " * 6
)
SRC_B = (
    "Lawmakers approved a temporary spending measure late Tuesday, averting a shutdown. Majority Leader Jane Doe "
    "said the vote 'protects families'. The measure now heads to the president. " * 6
)


class ScriptedProvider:
    """Answers each task with canned JSON. The first writer draft copies a source verbatim."""

    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls: list[str] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        if "meticulous news researcher" in system:
            self.calls.append("facts")
            return json.dumps({"headline_topic": "Stopgap bill", "facts": ["Senate voted 52-48"], "quotes": [], "category": "Politics"})
        if "senior news editor" in system:
            self.calls.append("writer")
            sid = int(user.split("SOURCE ")[1].split(" ")[0])
            return json.dumps({
                "headline": "Senate passes stopgap bill", "dek": "d", "body_md": SRC_A, "summary": "s",
                "key_points": ["k1"], "category": "Politics", "tags": ["congress"],
                "fact_map": [{"claim": "Senate voted 52-48", "source_ids": [sid]}],
            })
        if "reuses too much wording" in system:
            self.calls.append("rewrite")
            article_json, _, copied = user.partition("\n\nPHRASES COPIED FROM SOURCES")
            assert copied, "rewrite prompt should list the copied phrases"
            data = json.loads(article_json)
            data["body_md"] = (
                "Congress has bought itself more time. In a narrow 52-48 tally, senators cleared a short-term "
                "measure that funds agencies into late January, according to reporting from both outlets."
            )
            return json.dumps(data)
        if "fact-checker" in system:
            self.calls.append("factcheck")
            return json.dumps({"verdict": "pass", "unsupported": [], "notes": "ok"})
        self.calls.append("image_keywords")
        return json.dumps({"queries": ["capitol building"]})


@pytest.fixture
def pg_db():
    """A session on TEST_DATABASE_URL only. Never falls back to DATABASE_URL, so running the tests
    can't write to the real (possibly hosted) database configured in .env."""
    import os

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import models  # noqa: F401
    from app.db import run_migrations
    from app.services.prompts_store import seed_defaults

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set (e.g. postgresql+psycopg://newsai:newsai@localhost:5432/newsai_test)")
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect():
            pass
    except Exception as e:  # noqa: BLE001
        engine.dispose()
        pytest.skip(f"test database not reachable: {e}")
    run_migrations(engine)  # the real migrations, exactly as production runs them
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    seed_defaults(session)
    yield session
    session.close()
    engine.dispose()


def test_generate_for_cluster_end_to_end(pg_db, monkeypatch):
    db = pg_db
    from app.models import RawArticle, Source, StoryCluster
    from app.services import writer

    fake = ScriptedProvider()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [
        {"url": "https://img/safe.jpg", "credit": "Pexels", "safe": True},
        {"url": "https://img/ref.jpg", "credit": "Photo: Outlet A", "provider": "source", "safe": False},
    ])

    tag = uuid.uuid4().hex[:8]
    s1 = Source(name=f"Outlet A {tag}", url=f"https://a-{tag}.test/rss")
    s2 = Source(name=f"Outlet B {tag}", url=f"https://b-{tag}.test/rss")
    cluster = StoryCluster(title="Stopgap bill", status="ready")
    db.add_all([s1, s2, cluster])
    db.flush()
    a = RawArticle(source_id=s1.id, url=f"https://a-{tag}.test/1", title="Senate passes bill", text=SRC_A, cluster_id=cluster.id, status="clustered")
    b = RawArticle(source_id=s2.id, url=f"https://b-{tag}.test/1", title="Shutdown averted", text=SRC_B, cluster_id=cluster.id, status="clustered")
    db.add_all([a, b])
    db.commit()
    cluster_id = cluster.id

    try:
        gen = writer.generate_for_cluster(db, cluster)

        assert fake.calls.count("facts") == 2  # one fact sheet per outlet
        assert "rewrite" in fake.calls  # verbatim first draft triggered the originality gate
        assert gen.originality_detail["rewritten"] is True
        assert gen.originality_score > 0.9 and gen.originality_detail["flagged"] is False
        assert gen.fact_check["verdict"] == "pass"
        assert gen.image_url == "https://img/ref.jpg"  # the outlet's photo, credited; Review asks about rights
        assert {s.id for s in gen.sources} == {a.id, b.id}
        assert gen.status == "draft" and cluster.status == "generated"
        assert a.facts["facts"] == ["Senate voted 52-48"]  # cached for regenerate

        # Regenerate in place keeps the same row and source links
        again = writer.generate_for_cluster(db, cluster, style_note="brief", existing=gen)
        assert again.id == gen.id and len(again.sources) == 2
        assert fake.calls.count("facts") == 2  # facts were cached, not re-extracted
    finally:
        db.rollback()
        db.execute(text("DELETE FROM generated_articles WHERE cluster_id = :c"), {"c": cluster.id})
        db.execute(text("DELETE FROM sources WHERE id IN (:a, :b)"), {"a": s1.id, "b": s2.id})
        db.execute(text("DELETE FROM story_clusters WHERE id = :c"), {"c": cluster.id})
        db.commit()
    assert db.scalar(text("SELECT count(*) FROM generated_articles WHERE cluster_id = :c"), {"c": cluster_id}) == 0


def test_postgres_schema_matches_models_including_types(pg_db):
    """On Postgres (CI) the comparison includes column types, e.g. the pgvector dimensions."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db import Base

    ctx = MigrationContext.configure(pg_db.connection(), opts={"compare_type": True})
    assert compare_metadata(ctx, Base.metadata) == []
