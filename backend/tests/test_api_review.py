"""Editorial guard rails on the review endpoints."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import GeneratedArticle, GeneratedArticleSource, PipelineRun, RawArticle, Source, StoryCluster
from app.services import cluster as cluster_svc
from app.services.pipeline import AlreadyRunning, start_run

SOURCE_TEXT = (
    "The city council voted on Monday to approve a new transit plan that adds three bus lines and "
    "extends evening service hours across the northern districts starting next spring. " * 4
)


@pytest.fixture
def draft(db):
    src = Source(name="Outlet", url="https://outlet.test/rss")
    db.add(src)
    db.flush()
    c = StoryCluster(title="Transit plan", status="generated")
    db.add(c)
    db.flush()
    raw = RawArticle(source_id=src.id, url="https://outlet.test/1", title="Transit", text=SOURCE_TEXT, cluster_id=c.id)
    db.add(raw)
    db.flush()
    a = GeneratedArticle(
        cluster_id=c.id,
        headline="Council backs transit plan",
        slug="council-backs-transit-plan",
        body_md="Commuters in the north will get three more bus routes next year after a council vote.",
        status="draft",
        originality_score=1.0,
        originality_detail={"max_overlap": 0.0, "per_source": {}, "flagged": False, "threshold": 0.12},
        fact_check={"verdict": "pass", "unsupported": []},
    )
    db.add(a)
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=a.id, raw_article_id=raw.id))
    db.commit()
    return a


def _set(db, a, **fields):
    for k, v in fields.items():
        setattr(a, k, v)
    db.commit()


def test_cards_show_each_source_headline_once(api, db, draft):
    src = db.query(Source).first()
    for url, title in [("https://outlet.test/2", "  Council OKs   transit plan "), ("https://outlet.test/3", "transit")]:
        raw = RawArticle(source_id=src.id, url=url, title=title, text=SOURCE_TEXT)
        db.add(raw)
        db.flush()
        db.add(GeneratedArticleSource(generated_article_id=draft.id, raw_article_id=raw.id))
    db.commit()
    [card] = api.get("/api/articles").json()["items"]
    # spaces tidied; "transit" is the same wording as "Transit", so it is listed once
    assert sorted(h["title"] for h in card["source_headlines"]) == ["Council OKs transit plan", "Transit"]
    assert all(h["source"] == "Outlet" for h in card["source_headlines"])


def test_publish_requires_approval(api, draft):
    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "publish"})
    assert r.status_code == 409
    assert api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"}).status_code == 200
    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "publish"})
    assert r.status_code == 200 and r.json()["status"] == "published"


def test_risky_approve_needs_override_and_is_recorded(api, db, draft):
    _set(db, draft, fact_check={"verdict": "fail", "unsupported": [{"claim": "x", "reason": "y"}]})
    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"})
    assert r.status_code == 409 and "fact_check_failed" in r.json()["detail"]

    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "approve", "override": True})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    [override] = body["fact_check"]["overrides"]
    assert override["risks"] == ["fact_check_failed"] and override["by"] == "admin@test"


def test_editing_body_rescores_wording_and_marks_fact_check_stale(api, draft):
    copied = SOURCE_TEXT.split(".")[0] + "."
    r = api.patch(f"/api/articles/{draft.id}", json={"body_md": copied})
    assert r.status_code == 200
    body = r.json()
    assert body["originality_detail"]["edited"] is True
    assert body["originality_detail"]["flagged"] is True  # pasted straight from the source
    assert body["originality_score"] < 0.5
    assert body["fact_check"]["stale"] is True
    # ...so approving now needs an explicit override
    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"})
    assert r.status_code == 409


def test_editing_other_fields_keeps_checks(api, draft):
    r = api.patch(f"/api/articles/{draft.id}", json={"headline": "New headline", "tags": ["transit"]})
    assert r.status_code == 200
    assert r.json()["fact_check"].get("stale") is None
    assert r.json()["slug"] == "new-headline"


def test_recheck_reruns_fact_check(api, monkeypatch, db, draft):
    from app.api import articles

    _set(db, draft, fact_check={"verdict": "fail", "unsupported": [], "stale": True})
    monkeypatch.setattr(articles, "fact_check", lambda db, body, sources, **k: {"verdict": "pass", "unsupported": []})
    r = api.post(f"/api/articles/{draft.id}/recheck")
    assert r.status_code == 200
    fc = r.json()["fact_check"]
    assert fc["verdict"] == "pass" and "stale" not in fc


def test_regenerate_blocked_once_approved(api, db, draft):
    _set(db, draft, status="approved")
    r = api.post(f"/api/articles/{draft.id}/regenerate", json={"tone": "neutral"})
    assert r.status_code == 409 and "Move it back to review" in r.json()["detail"]


# ---- pipeline bookkeeping --------------------------------------------------------------------------


def _cluster_with_text(db, src, *, status, first_seen, updated_at=None, title="c"):
    c = StoryCluster(title=title, status=status, first_seen=first_seen, updated_at=updated_at or first_seen)
    db.add(c)
    db.flush()
    db.add(RawArticle(source_id=src.id, url=f"https://o.test/{title}", title=title, text="x" * 1000, cluster_id=c.id))
    db.commit()
    return c


def test_mark_ready_skips_expired_and_long_failed_clusters(db):
    now = datetime.now(timezone.utc)
    src = Source(name="O", url="https://o.test/rss")
    db.add(src)
    db.commit()
    fresh = _cluster_with_text(db, src, status="collecting", first_seen=now - timedelta(hours=7), title="fresh")
    _cluster_with_text(db, src, status="collecting", first_seen=now - timedelta(days=5), title="expired")
    retry = _cluster_with_text(db, src, status="failed", first_seen=now - timedelta(hours=7),
                               updated_at=now - timedelta(hours=2), title="retry")
    given_up = _cluster_with_text(db, src, status="failed", first_seen=now - timedelta(hours=7),
                                  updated_at=now - timedelta(hours=2), title="given-up")
    given_up.generation_attempts = cluster_svc.MAX_GENERATION_ATTEMPTS
    db.commit()

    ready = {c.title for c in cluster_svc.mark_ready_clusters(db)}
    assert ready == {fresh.title, retry.title}


def test_only_one_pipeline_run_at_a_time(db):
    first = start_run(db, "manual")
    with pytest.raises(AlreadyRunning):
        start_run(db, "cron")
    # A crashed run older than STALE_RUN is closed and a new one starts.
    first.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db.commit()
    second = start_run(db, "cron")
    db.refresh(first)
    assert first.status == "failed" and second.status == "running"
    assert db.query(PipelineRun).count() == 2


def test_failing_story_records_error_and_stops_after_max_attempts(db, monkeypatch):
    from types import SimpleNamespace

    from app.services import pipeline
    from app.services.llm.router import LLMError

    now = datetime.now(timezone.utc)
    src = Source(name="O", url="https://o.test/rss")
    db.add(src)
    db.commit()
    c = _cluster_with_text(db, src, status="collecting", first_seen=now - timedelta(hours=7), title="bad")
    always_available = SimpleNamespace(providers={"x": SimpleNamespace(available=lambda: True)})
    monkeypatch.setattr(pipeline, "get_router", lambda: always_available)

    def boom(db, cluster):
        raise LLMError("Writer returned no body")

    monkeypatch.setattr(pipeline, "generate_for_cluster", boom)

    for attempt in range(1, cluster_svc.MAX_GENERATION_ATTEMPTS + 2):
        c.updated_at = now - timedelta(hours=2)  # pretend the hourly back-off has passed
        db.commit()
        stats = pipeline.step_generate(db, [], limit=5)
        db.refresh(c)
        tried = attempt <= cluster_svc.MAX_GENERATION_ATTEMPTS
        assert stats["failed"] == (1 if tried else 0), attempt
    assert c.status == "failed"
    assert c.generation_attempts == cluster_svc.MAX_GENERATION_ATTEMPTS
    assert "Writer returned no body" in c.last_error
