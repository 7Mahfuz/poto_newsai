"""Ecosystem Map: entities from filings, listings and stories; aliases and merging; the graph; asking questions."""

import json
from datetime import date

from app.models import Entity, EntityLink, EntityMention, Opportunity, Signal
from app.services import ecosystem as eco
from app.services.llm.router import LLMRouter


def _signal(db, **kw):
    s = Signal(
        kind="form_d", source_ref=kw.pop("ref", "0002148440-26-000002"), company="Treseder AI, Inc.", city="Baltimore", state="MD",
        amount=1_250_000, amount_text="$1.2M", filed_on=date(2026, 12, 4), title="Treseder AI, Inc. raised $1.2M", url="https://sec.gov/x",
        is_fund=False, is_amendment=False, status="new",
        details={"industry": "Telecommunications", "people": [{"name": "Alexandra Lauren Rudow", "roles": ["Executive Officer", "Director"]}]},
        **kw,
    )
    db.add(s)
    db.commit()
    return s


EXTRACTION = {
    "entities": [
        {"name": "TEDCO", "aka": ["Maryland Technology Development Corporation"], "kind": "investor", "description": "Maryland's state tech investor", "role": "invested $500,000", "location": "Columbia, MD"},
        {"name": "Treseder AI", "aka": [], "kind": "company", "description": "Baltimore AI startup", "role": "received the investment", "location": "Baltimore, MD"},
        {"name": "Alexandra Rudow", "aka": [], "kind": "person", "description": "CEO of Treseder AI", "role": "quoted", "location": ""},
        {"name": "investors", "kind": "nonsense"},
    ],
    "links": [
        {"from": "TEDCO", "to": "Treseder AI", "relation": "funded", "evidence": "TEDCO invested $500,000"},
        {"from": "Alexandra Rudow", "to": "Treseder AI", "relation": "leads", "evidence": "CEO"},
        {"from": "Nobody", "to": "Treseder AI", "relation": "funded"},
    ],
}


def test_keys_match_the_same_name_written_differently():
    assert eco.entity_key("Treseder AI, Inc.") == eco.entity_key("TRESEDER AI") == "treseder ai"
    assert eco.entity_key("Alexandra Lauren Rudow", "person") == eco.entity_key("Dr. Alexandra Rudow", "person") == "p:alexandra rudow"


def test_grouped_citations_are_split():
    assert eco.cite_each("Neurava raised $500,000 [R1, R2]; see also [R3;R7] and [R4].") == (
        "Neurava raised $500,000 [R1] [R2]; see also [R3] [R7] and [R4]."
    )


def test_filing_and_story_land_on_the_same_entities(db):
    sig = _signal(db)
    eco.ingest_signal(db, sig)
    db.commit()
    eco.ingest_signal(db, sig)  # read once
    assert db.query(Entity).count() == 2
    eco.apply_extraction(db, EXTRACTION, "post", 23001, "TEDCO invests in Treseder AI", "https://potomac24.com/a", date(2026, 12, 5))
    db.commit()
    names = {e.name: e for e in db.query(Entity)}
    assert set(names) == {"Treseder AI, Inc.", "Alexandra Lauren Rudow", "TEDCO"}  # matched, not duplicated
    assert names["Treseder AI, Inc."].mentions == 2 and names["Alexandra Lauren Rudow"].mentions == 2
    # The long name is an alias now: a later story using it finds TEDCO.
    assert eco.find(db, "Maryland Technology Development Corporation", "organization").id == names["TEDCO"].id
    rels = {(db.get(Entity, ln.a_id).name, ln.relation, db.get(Entity, ln.b_id).name) for ln in db.query(EntityLink)}
    assert ("TEDCO", "funded", "Treseder AI, Inc.") in rels and ("Alexandra Lauren Rudow", "leads", "Treseder AI, Inc.") in rels
    g = eco.graph(db)
    assert len(g["nodes"]) == 3 and len(g["links"]) == 2  # the two "leads" links (filing + story) are one edge of weight 2
    assert max(ln["weight"] for ln in g["links"]) == 2
    focused = eco.graph(db, q="tedco")
    assert {n["name"] for n in focused["nodes"]} == {"TEDCO", "Treseder AI, Inc."}
    d = eco.detail(db, names["Treseder AI, Inc."].id)
    assert {c["name"] for c in d["connections"]} == {"TEDCO", "Alexandra Lauren Rudow"}
    assert [t["source_type"] for t in d["timeline"]] == ["post", "signal"]  # newest first


def test_listing_and_merge(db):
    o = Opportunity(kind="funding", status="approved", title="Builder Fund", organizer="TEDCO", amount="Up to $100,000")
    db.add(o)
    db.commit()
    eco.ingest_structured(db)
    tedco = db.query(Entity).filter_by(name="TEDCO").one()
    fund = db.query(Entity).filter_by(name="Builder Fund").one()
    assert fund.kind == "program" and db.query(EntityLink).filter_by(a_id=tedco.id, b_id=fund.id, relation="runs").count() == 1
    dup = eco.resolve(db, "Maryland Technology Development Corp", "investor")
    eco.mention(db, dup, "post", 5, "A story")
    eco.link(db, dup, fund, "runs", "post", 5)
    db.commit()
    merged = eco.merge(db, dup.id, tedco.id)
    assert merged.id == tedco.id and db.get(Entity, dup.id) is None
    assert db.query(EntityMention).filter_by(entity_id=tedco.id).count() == 2
    assert db.query(EntityLink).filter_by(a_id=tedco.id, b_id=fund.id).count() == 2  # different records: both kept
    assert eco.find(db, "Maryland Technology Development Corp", "organization").id == tedco.id
    renamed = eco.update(db, tedco.id, name="TEDCO (Maryland)")
    assert eco.find(db, "TEDCO", "organization").id == renamed.id  # the old name still finds it


def test_api_build_graph_and_ask(api, sqlite_session_factory, monkeypatch):
    class FakeAI:
        name = "gemini"
        last_model = "fake"

        def __init__(self):
            self.calls = []

        def available(self):
            return True

        def complete(self, system, user, **kw):
            self.calls.append((system, user))
            if "map of the innovation ecosystem" in system:
                return json.dumps(EXTRACTION)
            return json.dumps({"answer": "TEDCO invested $500,000 in Treseder AI [R1] [R2].", "follow_ups": ["Who leads Treseder AI?"]})

    fake = FakeAI()
    monkeypatch.setattr(eco, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(eco, "session_factory", sqlite_session_factory)
    from app.services import magazine

    post = {"id": 23001, "title": "TEDCO invests in Treseder AI", "link": "https://potomac24.com/a", "date": "2026-12-05T10:00:00", "section": "Funding", "excerpt": "e"}
    monkeypatch.setattr(magazine, "search_posts", lambda **kw: {"items": [post], "total_pages": 1})
    monkeypatch.setattr(magazine, "fetch_full_posts", lambda ids: {23001: {"content": {"rendered": "<p>TEDCO invested $500,000 in Treseder AI.</p>"}}})

    started = []
    monkeypatch.setattr(eco.threading, "Thread", lambda target, args, **kw: type("T", (), {"start": lambda self: started.append(target(*args))})())
    r = api.post("/api/ecosystem/build", json={"count": 5})
    assert r.status_code == 202
    st = api.get("/api/ecosystem/status").json()
    assert st["running"] is False and st["done"] == 1 and st["stories_read"] == 1 and st["entities"] == 3
    graph = api.get("/api/ecosystem/graph").json()
    assert {n["name"] for n in graph["nodes"]} == {"TEDCO", "Treseder AI", "Alexandra Rudow"}
    # Read once: a second build finds nothing new.
    api.post("/api/ecosystem/build", json={"count": 5})
    assert api.get("/api/ecosystem/status").json()["done"] == 0

    ans = api.post("/api/ecosystem/ask", json={"question": "How much did TEDCO invest in Treseder AI?"}).json()
    assert ans["answer"].startswith("TEDCO invested") and ans["follow_ups"]
    assert ans["records"][0]["type"] == "entity" and ans["records"][0]["cited"]
    assert any(r["type"] == "post" and r["url"] == "https://potomac24.com/a" for r in ans["records"])
    asked = fake.calls[-1][1]
    assert "[R1] (entity)" in asked and "TEDCO funded Treseder AI" in asked
    assert api.post("/api/ecosystem/ask", json={"question": "hi"}).status_code == 422

    tid = next(n["id"] for n in graph["nodes"] if n["name"] == "TEDCO")
    assert api.patch(f"/api/ecosystem/entities/{tid}", json={"hidden": True}).status_code == 200
    assert "TEDCO" not in {n["name"] for n in api.get("/api/ecosystem/graph").json()["nodes"]}


def test_a_failed_start_does_not_leave_the_map_stuck(db, monkeypatch):
    import pytest

    def boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(eco, "_set_state", boom)
    with pytest.raises(RuntimeError):
        eco.start_build(db, 5)
    assert not eco._build_lock.locked()
