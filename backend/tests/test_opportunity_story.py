"""Writing a news draft from Funding / Pitch competition cards and sending it to the Review queue."""

import json
from datetime import date, timedelta

import pytest

from app.models import DraftJob, GeneratedArticle, Opportunity, RawArticle
from app.services import opportunity_story as story
from app.services.llm.router import LLMRouter

TODAY = date.today()
BODY = (
    "TEDCO is accepting applications for its Builder Fund, which offers up to $100,000 to early-stage "
    "Maryland companies. Applications close soon. Founders can apply on the TEDCO website."
)


class FakeProvider:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if "funding program or pitch competition that readers can still apply to" in system:
            ids = [int(part.split(" ")[0]) for part in user.split("SOURCE ")[1:]]
            return json.dumps({
                "headline": "TEDCO opens Builder Fund applications", "dek": "d", "body_md": BODY,
                "summary": "s", "key_points": ["k"], "category": "Business", "tags": ["tedco"],
                "fact_map": [{"claim": "up to $100,000", "source_ids": ids}],
            })
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        if "meticulous news researcher" in system:
            raise AssertionError("card facts must not be re-extracted by the AI")
        return json.dumps({"queries": ["startup office"]})

    def writer_inputs(self) -> list[str]:
        return [u for s, u in self.calls if "readers can still apply to" in s]


@pytest.fixture
def fake_llm(monkeypatch):
    from app.services import writer

    fake = FakeProvider()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [
        {"url": "https://images.example/stock.jpg", "thumb": "", "credit": "Pexels", "link": "", "provider": "pexels", "license": "Pexels", "safe": True}
    ])
    return fake


@pytest.fixture
def jobs_inline(sqlite_session_factory, monkeypatch):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    return draft_jobs


def card(db, title="TEDCO Builder Fund", *, kind="funding", status="approved", days=20, **kw) -> Opportunity:
    o = Opportunity(
        kind=kind, status=status, title=title, organizer=kw.pop("organizer", "TEDCO"), amount=kw.pop("amount", "Up to $100,000"),
        deadline=TODAY + timedelta(days=days) if days is not None else None, region="MD",
        eligibility="Maryland companies under three years old.", summary="Pre-seed money for Maryland founders.",
        apply_url=kw.pop("apply_url", "https://tedco.example/apply"), source_url=kw.pop("source_url", f"https://tedco.example/{title.replace(' ', '-')}"),
        **kw,
    )
    db.add(o)
    db.commit()
    return o


def test_fact_sheet_holds_only_what_the_card_says(db):
    o = card(db)
    lines = story.fact_lines(o)
    assert lines[0] == '"TEDCO Builder Fund" is a funding program run by TEDCO.'
    assert "Funding: Up to $100,000." in lines
    assert any(line.startswith("The application deadline is ") for line in lines)
    assert "Apply at: https://tedco.example/apply" in lines
    bare = card(db, "Pitch Night", kind="pitch", days=None, organizer=None, amount=None, apply_url=None)
    assert "No application deadline is stated." in story.fact_lines(bare)
    assert story.fact_lines(bare)[0] == '"Pitch Night" is a pitch competition.'


def test_one_card_becomes_a_draft_in_the_review_queue(api, db, fake_llm, jobs_inline):
    o = card(db)
    r = api.post("/api/opportunities/write-story", json={"ids": [o.id], "tone": "brief", "note": "Lead with the money"})
    assert r.status_code == 202, r.text
    assert r.json()["origin"] == "cards" and r.json()["picked"] == 1

    job = db.query(DraftJob).one()
    db.refresh(job)
    assert job.status == "done", job.error
    gen = db.get(GeneratedArticle, job.article_id)
    assert gen.status == "draft" and gen.headline == "TEDCO opens Builder Fund applications"
    assert [s.url.startswith(story.card_url_prefix(o.id)) for s in gen.sources] == [True]
    assert gen.sources[0].status == "manual"

    sent = fake_llm.writer_inputs()[0]
    assert "Up to $100,000" in sent and "Lead with the money" in sent and "250-350 words" in sent
    assert "ROUNDUP" not in sent

    # It shows on the Review queue list and on the card.
    queue = api.get("/api/articles", params={"status": "draft"}).json()
    assert any(a["id"] == gen.id for a in queue["items"])
    item = api.get("/api/opportunities", params={"kind": "funding"}).json()["items"][0]
    assert item["stories"] == [{"id": gen.id, "headline": gen.headline, "status": "draft"}]


def test_several_cards_make_one_roundup_soonest_deadline_first(api, db, fake_llm, jobs_inline):
    later = card(db, "Later Grant", days=40)
    sooner = card(db, "Sooner Pitch", kind="pitch", days=5)
    r = api.post("/api/opportunities/write-story", json={"ids": [later.id, sooner.id]})
    assert r.status_code == 202, r.text
    gen = db.query(GeneratedArticle).one()
    sent = fake_llm.writer_inputs()[0]
    assert "ROUNDUP of 2 funding programs and pitch competitions" in sent
    assert sent.index("Sooner Pitch") < sent.index("Later Grant")
    assert len(gen.sources) == 2
    for listing in api.get("/api/opportunities", params={"kind": "funding"}).json()["items"]:
        assert listing["stories"][0]["id"] == gen.id


def test_only_live_open_cards_can_be_written_up(api, db, fake_llm, jobs_inline):
    waiting = card(db, "Waiting", status="review")
    closed = card(db, "Closed", days=-3)
    gone = 99999
    r = api.post("/api/opportunities/write-story", json={"ids": [waiting.id]})
    assert r.status_code == 422 and "Approve these first" in r.json()["detail"]
    r = api.post("/api/opportunities/write-story", json={"ids": [closed.id]})
    assert r.status_code == 422 and "already closed" in r.json()["detail"]
    r = api.post("/api/opportunities/write-story", json={"ids": [gone]})
    assert r.status_code == 422 and "deleted" in r.json()["detail"]
    r = api.post("/api/opportunities/write-story", json={"ids": []})
    assert r.status_code == 422
    assert db.query(DraftJob).count() == 0


def test_card_hidden_after_queueing_fails_the_job_readably(db, fake_llm, sqlite_session_factory, monkeypatch):
    from app.services import draft_jobs

    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", lambda job_id: None)  # don't run yet
    o = card(db)
    job = draft_jobs.create(db, {"opportunity_ids": [o.id], "tone": "neutral", "note": None}, title=o.title)
    o.status = "hidden"
    db.commit()
    draft_jobs.run(job.id)
    db.refresh(job)
    assert job.status == "failed" and "Approve these first" in job.error


def test_regenerating_keeps_the_card_writer_and_roundup(api, db, fake_llm, jobs_inline):
    a, b = card(db, "Grant A"), card(db, "Grant B", days=9)
    api.post("/api/opportunities/write-story", json={"ids": [a.id, b.id]})
    gen = db.query(GeneratedArticle).one()
    r = api.post(f"/api/articles/{gen.id}/regenerate", json={"tone": "neutral"})
    assert r.status_code == 200, r.text
    assert len(fake_llm.writer_inputs()) == 2
    assert "ROUNDUP of 2 funding programs" in fake_llm.writer_inputs()[1]


def test_uploaded_card_picture_is_used_first(api, db, fake_llm, jobs_inline):
    o = card(db, image_url="https://api.example/api/uploads/abc123", image_credit="Photo: TEDCO")
    api.post("/api/opportunities/write-story", json={"ids": [o.id]})
    gen = db.query(GeneratedArticle).one()
    assert gen.image_url == "https://api.example/api/uploads/abc123" and gen.image_credit == "Photo: TEDCO"


def test_page_picture_is_shown_with_a_rights_caution(api, db, fake_llm, jobs_inline):
    o = card(db, image_url="https://tedco.example/hero.jpg")
    api.post("/api/opportunities/write-story", json={"ids": [o.id]})
    gen = db.query(GeneratedArticle).one()
    assert gen.image_url == "https://tedco.example/hero.jpg"  # shown by default, credited, rights unconfirmed
    assert gen.image_candidates[0]["url"] == "https://tedco.example/hero.jpg" and gen.image_candidates[0]["safe"] is False


def test_find_new_ignores_our_own_card_copies(db):
    from app.services import opportunities as svc

    o = card(db, "Grant program for Maryland")
    src = story.internal_source(db)
    db.add(RawArticle(source_id=src.id, url=f"{story.card_url_prefix(o.id)}x", title="Grant program for Maryland", text="t", status="manual"))
    db.commit()
    assert svc.collected_candidates(db, "funding") == []


def test_auto_linked_link_targets_are_repaired():
    from app.services.writer import repair_links

    broken = "Apply through the [portal]([https://example.org](https://example.org)https://example.org/fund/apply)."
    assert repair_links(broken) == "Apply through the [portal](https://example.org/fund/apply)."
    fine = "See [the fund](https://example.org/fund) and https://example.org/other."
    assert repair_links(fine) == fine
