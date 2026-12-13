"""AI review tools (headline ideas, quick edits), editor image search and living-story updates."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.models import GeneratedArticle, GeneratedArticleSource, RawArticle, Source, StoryCluster
from app.services.llm.router import LLMRouter

from tests.test_api_compose import ORIGINAL_BODY, TEXT_A, TEXT_B

NOW = datetime.now(timezone.utc)


class Fake:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if "copy editor. Suggest alternative headlines" in system:
            return json.dumps({"options": [
                {"headline": "Schools get 4% more", "dek": "Budget passes", "angle": "Key number"},
                {"headline": "  ", "dek": "skipped: empty"},
                {"headline": "Rural classrooms win in budget", "angle": "Local"},
            ]})
        if "copy editor. Edit the article body" in system:
            return json.dumps({"body_md": "Shorter text.", "summary_of_changes": "Cut a third."})
        if "meticulous news researcher" in system:
            return json.dumps({"facts": ["fact"], "quotes": [], "category": "Politics"})
        if "senior news editor" in system:
            ids = [int(p.split(" ")[0]) for p in user.split("SOURCE ")[1:]]
            return json.dumps({
                "headline": "Updated: budget signed", "dek": "d", "body_md": "*Updated: governor signed it.*\n\n" + ORIGINAL_BODY,
                "summary": "s", "key_points": ["k"], "category": "Politics", "tags": ["schools"],
                "fact_map": [{"claim": "signed", "source_ids": ids}],
            })
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        return json.dumps({"queries": ["classroom"]})


@pytest.fixture
def fake(monkeypatch):
    from app.services import writer

    f = Fake()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": f}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    return f


@pytest.fixture
def published(db):
    """A published story; one more article about it arrived after publication."""
    a_src, b_src = Source(name="Outlet A", url="https://a.test/rss"), Source(name="Outlet B", url="https://b.test/rss")
    db.add_all([a_src, b_src])
    db.flush()
    c = StoryCluster(title="Budget", status="generated")
    db.add(c)
    db.flush()
    old = RawArticle(source_id=a_src.id, url="https://a.test/1", title="Budget passes", text=TEXT_A, cluster_id=c.id,
                     fetched_at=NOW - timedelta(days=2))
    new = RawArticle(source_id=b_src.id, url="https://b.test/9", title="Governor signs budget", text=TEXT_B,
                     cluster_id=c.id, fetched_at=NOW - timedelta(hours=1))
    db.add_all([old, new])
    db.flush()
    art = GeneratedArticle(
        cluster_id=c.id, headline="Budget passes", slug="budget-passes", body_md=ORIGINAL_BODY, status="published",
        reviewed_at=NOW - timedelta(days=1), image_url="https://images.test/p.jpg", image_credit="Photo: Pexels",
        created_at=NOW - timedelta(days=1, hours=2),
    )
    db.add(art)
    db.flush()
    db.add(GeneratedArticleSource(generated_article_id=art.id, raw_article_id=old.id))
    db.commit()
    return {"cluster": c, "article": art, "new": new}


def test_headline_ideas(api, fake, published):
    r = api.post(f"/api/articles/{published['article'].id}/headlines")
    assert r.status_code == 200, r.text
    opts = r.json()["options"]
    assert [o["headline"] for o in opts] == ["Schools get 4% more", "Rural classrooms win in budget"]
    assert ORIGINAL_BODY in fake.calls[-1][1]


def test_polish_returns_a_preview_and_saves_nothing(api, db, fake, published):
    art = published["article"]
    assert api.post(f"/api/articles/{art.id}/polish", json={"action": "shorter"}).status_code == 409  # published

    art.status = "draft"
    db.commit()
    r = api.post(f"/api/articles/{art.id}/polish", json={"action": "shorter", "body_md": "Unsaved edit."})
    assert r.status_code == 200, r.text
    assert r.json()["body_md"] == "Shorter text."
    assert "Unsaved edit." in fake.calls[-1][1] and "two thirds" in fake.calls[-1][1]
    db.expire_all()
    assert db.get(GeneratedArticle, art.id).body_md == ORIGINAL_BODY

    assert api.post(f"/api/articles/{art.id}/polish", json={"action": "funnier"}).status_code == 422


def test_image_search_adds_new_candidates_first(api, db, published, monkeypatch):
    from app.api import articles

    art = published["article"]
    art.image_candidates = [{"url": "https://images.test/old.jpg", "safe": True}]
    db.commit()
    found = [{"url": "https://images.test/harbor.jpg", "safe": True}, {"url": "https://images.test/old.jpg", "safe": True}]
    monkeypatch.setattr(articles.images, "find_candidates", lambda q, refs, people=(): found if q == ["Baltimore harbor"] else [])

    r = api.post(f"/api/articles/{art.id}/images/search", json={"query": "Baltimore harbor"})
    assert r.status_code == 200, r.text
    assert [c["url"] for c in r.json()["image_candidates"]] == ["https://images.test/harbor.jpg", "https://images.test/old.jpg"]

    r = api.post(f"/api/articles/{art.id}/images/search", json={"query": "nothing here"})
    assert r.status_code == 404


def test_stories_report_news_since_published(api, published):
    [story] = [s for s in api.get("/api/stories").json() if s["id"] == published["cluster"].id]
    assert story["published_id"] == published["article"].id
    assert story["new_since_published"] == 1
    assert story["update_draft_id"] is None


def test_write_update_creates_a_new_draft_and_keeps_the_published_one(api, db, fake, published):
    cid, pub = published["cluster"].id, published["article"]
    r = api.post(f"/api/stories/{cid}/update")
    assert r.status_code == 201, r.text
    upd = r.json()
    assert upd["id"] != pub.id and upd["status"] == "draft"
    assert upd["body_md"].startswith("*Updated:")
    assert upd["image_url"] == "https://images.test/p.jpg"  # keeps the published photo
    assert f"#{pub.id}" in upd["reviewer_notes"]

    writer_input = next(u for s, u in fake.calls if "A story was already" in s)
    assert "PUBLISHED VERSION" in writer_input and f"SOURCE {published['new'].id}" in writer_input

    db.expire_all()
    assert db.get(GeneratedArticle, pub.id).status == "published"
    [story] = [s for s in api.get("/api/stories").json() if s["id"] == cid]
    assert story["update_draft_id"] == upd["id"]


def test_update_needs_a_published_article_and_new_text(api, db, fake, published):
    new = published["new"]
    new.text = None
    db.commit()
    r = api.post(f"/api/stories/{published['cluster'].id}/update")
    assert r.status_code == 409 and "nothing to add" in r.json()["detail"]

    published["article"].status = "approved"
    db.commit()
    assert api.post(f"/api/stories/{published['cluster'].id}/update").status_code == 409


def test_follow_up_articles_join_a_recently_published_story(db, published, monkeypatch):
    from app.services import cluster as cl

    c = published["cluster"]
    c.centroid, c.embedding_provider = [1.0, 0.0], "local"
    other = StoryCluster(title="Old published", status="generated", centroid=[0.0, 1.0], embedding_provider="local")
    db.add(other)
    db.flush()
    db.add(GeneratedArticle(cluster_id=other.id, headline="h", slug="h", body_md="b", status="published",
                            reviewed_at=NOW - timedelta(days=30)))
    src = db.query(Source).first()
    follow = RawArticle(source_id=src.id, url="https://a.test/follow", title="Budget follow-up", text="x", status="extracted")
    stale = RawArticle(source_id=src.id, url="https://a.test/stale", title="Old story follow-up", text="y", status="extracted")
    db.add_all([follow, stale])
    db.commit()

    vecs = {"Budget follow-up": [1.0, 0.0], "Old story follow-up": [0.0, 1.0]}
    monkeypatch.setattr(cl, "embed_texts", lambda texts: ([vecs[t.split("\n")[0]] for t in texts], "local"))
    monkeypatch.setattr(cl, "similarity_threshold", lambda p: 0.9)
    cl.cluster_new_articles(db)

    db.expire_all()
    assert db.get(RawArticle, follow.id).cluster_id == c.id  # published yesterday: joins it
    assert db.get(RawArticle, stale.id).cluster_id not in (c.id, other.id)  # published a month ago: new story
    assert db.get(StoryCluster, c.id).status == "generated"  # collecting never triggers a second automatic draft
