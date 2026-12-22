"""Editors tick articles (from one or several stories) and ask the AI to build a new draft from them."""

import json

import pytest

from app.models import GeneratedArticle, RawArticle, Source, StoryCluster
from app.services.llm.router import LLMRouter

TEXT_A = "The state legislature approved a budget on Friday that raises school funding by four percent. " * 12
TEXT_B = "Teachers unions welcomed the vote, saying the increase would ease classroom crowding in rural districts. " * 12
ORIGINAL_BODY = (
    "Schools across the state will see more money next year. Lawmakers signed off on a spending plan with a "
    "four percent bump for education, and teacher groups called it a relief for crowded rural classrooms."
)


class FakeProvider:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.writer_inputs: list[str] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        if "meticulous news researcher" in system:
            return json.dumps({"facts": ["Budget raises school funding 4%"], "quotes": [], "category": "Education"})
        if "senior news editor" in system:
            self.writer_inputs.append(user)
            ids = [int(part.split(" ")[0]) for part in user.split("SOURCE ")[1:]]
            return json.dumps({
                "headline": "State budget lifts school funding", "dek": "d", "body_md": ORIGINAL_BODY,
                "summary": "s", "key_points": ["k"], "category": "Politics", "tags": ["schools"],
                "fact_map": [{"claim": "4% increase", "source_ids": ids}],
            })
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        return json.dumps({"queries": ["school classroom"]})


@pytest.fixture
def fake_llm(monkeypatch):
    from app.services import writer

    fake = FakeProvider()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    return fake


@pytest.fixture
def two_stories(db):
    """Two different stories, each with one article, plus one article whose text isn't extracted yet."""
    src_a, src_b = Source(name="Outlet A", url="https://a.test/rss"), Source(name="Outlet B", url="https://b.test/rss")
    db.add_all([src_a, src_b])
    db.flush()
    c1, c2 = StoryCluster(title="Budget vote"), StoryCluster(title="Union reaction")
    db.add_all([c1, c2])
    db.flush()
    a = RawArticle(source_id=src_a.id, url="https://a.test/1", title="Budget passes", text=TEXT_A, cluster_id=c1.id)
    b = RawArticle(source_id=src_b.id, url="https://b.test/1", title="Unions react", text=TEXT_B, cluster_id=c2.id)
    pending = RawArticle(source_id=src_b.id, url="https://b.test/2", title="Not extracted", cluster_id=c2.id)
    db.add_all([a, b, pending])
    db.commit()
    return {"a": a, "b": b, "pending": pending, "c1": c1, "c2": c2}


def test_compose_from_articles_in_different_stories(api, db, fake_llm, two_stories):
    a, b = two_stories["a"], two_stories["b"]
    r = api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id, a.id], "tone": "brief", "note": "Lead with rural schools"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["headline"] == "State budget lifts school funding"
    assert body["cluster_id"] is None
    assert sorted(s["id"] for s in body["sources"]) == sorted([a.id, b.id])  # duplicates dropped

    [writer_input] = fake_llm.writer_inputs
    assert f"SOURCE {a.id}" in writer_input and f"SOURCE {b.id}" in writer_input
    assert "250-350 words" in writer_input and "Lead with rural schools" in writer_input

    # The stories the articles came from are untouched: they can still get their own automatic drafts.
    for c in (two_stories["c1"], two_stories["c2"]):
        db.refresh(c)
        assert c.status == "collecting"


def test_compose_rejects_articles_without_text(api, fake_llm, two_stories):
    r = api.post("/api/stories/compose", json={"raw_article_ids": [two_stories["a"].id, two_stories["pending"].id]})
    assert r.status_code == 422
    assert "hasn't been extracted" in r.json()["detail"] and "Not extracted" in r.json()["detail"]
    assert fake_llm.writer_inputs == []


def test_compose_unknown_article_and_too_many(api, fake_llm, two_stories):
    assert api.post("/api/stories/compose", json={"raw_article_ids": [999]}).status_code == 404
    r = api.post("/api/stories/compose", json={"raw_article_ids": list(range(1, 10))})
    assert r.status_code == 422 and "at most 8" in r.json()["detail"]
    assert api.post("/api/stories/compose", json={"raw_article_ids": []}).status_code == 422


def test_composed_draft_can_be_regenerated_from_its_own_sources(api, db, fake_llm, two_stories):
    a, b = two_stories["a"], two_stories["b"]
    draft_id = api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).json()["id"]
    r = api.post(f"/api/articles/{draft_id}/regenerate", json={"tone": "detailed"})
    assert r.status_code == 200, r.text
    assert sorted(s["id"] for s in r.json()["sources"]) == sorted([a.id, b.id])
    assert "900-1,000 words" in fake_llm.writer_inputs[-1]
    assert db.query(GeneratedArticle).count() == 1  # rewritten in place, not duplicated


def test_stories_list_reports_which_articles_have_text(api, two_stories):
    stories = api.get("/api/stories").json()
    flags = {art["title"]: art["has_text"] for s in stories for art in s["articles"]}
    assert flags == {"Budget passes": True, "Unions react": True, "Not extracted": False}
