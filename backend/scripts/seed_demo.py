"""Load one FICTIONAL demo draft (no AI keys needed) to explore the review screen.

    python scripts/seed_demo.py           # add it
    python scripts/seed_demo.py --remove  # remove it
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, init_db
from app.models import GeneratedArticle, GeneratedArticleSource, RawArticle, Source, StoryCluster
from app.services import images, originality

TAG = "demo-fictional"

if "--remove" in sys.argv:
    with SessionLocal() as db:
        db.execute(text("DELETE FROM generated_articles WHERE slug LIKE 'demo-%'"))
        db.execute(text("DELETE FROM story_clusters WHERE title LIKE '[DEMO]%'"))
        db.execute(text("DELETE FROM sources WHERE url LIKE 'https://demo-%'"))
        db.commit()
    print("removed")
    sys.exit()

init_db()
A = ("RIVERTON - The Riverton City Council voted 7-2 on Tuesday to approve a $48 million plan that adds twelve "
     "electric bus routes across the city's northern districts by the end of 2027. Council member Ana Ruiz said the plan "
     "would cut average commute times. Funding comes from a state grant and a new parking fee. " * 4)
B = ("Riverton will add a dozen electric bus lines after a council vote this week. The $48 million transit expansion, "
     "backed 7-2, targets neighborhoods north of the river. Opponents questioned the parking fee that pays for part of it. " * 4)
C = ("State transportation officials confirmed Riverton's grant award of $30 million for zero-emission buses, part of "
     "a statewide program announced in March. " * 5)

with SessionLocal() as db:
    outlets = [("Riverton Ledger (demo)", A), ("Valley Public Radio (demo)", B), ("State DOT (demo)", C)]
    cluster = StoryCluster(title="[DEMO] Riverton approves electric bus expansion", status="generated")
    db.add(cluster)
    db.flush()
    raws = []
    for i, (name, body) in enumerate(outlets):
        s = Source(name=name, url=f"https://demo-{i}.example/rss", category="US", health="ok")
        db.add(s)
        db.flush()
        r = RawArticle(source_id=s.id, url=f"https://demo-{i}.example/story", title=body[:80].split(" - ")[-1], text=body,
                       cluster_id=cluster.id, status="clustered",
                       facts={"facts": [f.strip() for f in body.split(".")[:3] if f.strip()],
                              "quotes": [{"speaker": "Ana Ruiz", "text": "This cuts commute times"}] if i == 0 else []})
        db.add(r)
        raws.append(r)
    db.flush()
    body = (
        "Riverton is getting a dozen new electric bus lines. In a 7-2 vote on Tuesday, the city council backed a "
        "$48 million expansion aimed at neighborhoods north of the river, with service planned by the end of 2027.\n\n"
        "## How it will be paid for\n\nA $30 million state grant for zero-emission buses, confirmed by state transportation "
        "officials, covers most of the cost. The rest comes from a new parking fee, which drew objections from the two "
        "council members who voted no.\n\nCouncil member Ana Ruiz argued the routes would shorten trips for commuters in "
        "the northern districts, saying the plan \"cuts commute times.\"\n\nThe grant is part of a statewide program "
        "announced in March."
    )
    score, detail = originality.check(body, {r.id: r.text for r in raws})
    cands = images.find_candidates(["electric bus", "city bus"], [])
    safe = next((c for c in cands if c["safe"]), None)
    g = GeneratedArticle(
        cluster_id=cluster.id, headline="Riverton approves $48 million electric bus expansion", slug="demo-riverton-bus",
        dek="Twelve new routes will serve the north side by 2027, funded by a state grant and a contested parking fee.",
        body_md=body, summary="Riverton's council voted 7-2 for a $48M plan adding 12 electric bus routes in the northern districts by 2027. A $30M state grant and a new parking fee pay for it.",
        key_points=["Council vote was 7-2", "12 electric routes, north side, by end of 2027", "$30M from a state zero-emission grant", "New parking fee covers the rest and drew opposition"],
        fact_map=[{"claim": "Council voted 7-2 on Tuesday", "source_ids": [raws[0].id, raws[1].id]},
                  {"claim": "$48 million plan adds 12 electric routes by end of 2027", "source_ids": [raws[0].id, raws[1].id]},
                  {"claim": "State confirmed a $30 million zero-emission grant", "source_ids": [raws[2].id]},
                  {"claim": "Parking fee drew objections", "source_ids": [raws[1].id]},
                  {"claim": "Ana Ruiz said the plan cuts commute times", "source_ids": [raws[0].id]}],
        category="US", tags=["transit", "electric buses", "local government"],
        image_url=safe["url"] if safe else None, image_credit=safe["credit"] if safe else None, image_candidates=cands,
        originality_score=score, originality_detail={**detail, "flagged": False}, model_used="demo (no AI call)", prompt_version=1,
        fact_check={"verdict": "pass", "unsupported": [], "notes": "All claims supported by at least one fact sheet."},
    )
    db.add(g)
    db.flush()
    for r in raws:
        db.add(GeneratedArticleSource(generated_article_id=g.id, raw_article_id=r.id))
    db.commit()
    print("draft", g.id, "originality", score, "images", len(cands), [c["provider"] for c in cands])
