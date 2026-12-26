"""What a draft still needs before approving: the card label, the "Needs" filter and the dashboard numbers."""

import pytest

from app.models import GeneratedArticle
from app.services import review_state

PASS = {"verdict": "pass"}
PHOTO = [{"url": "https://x.example/p.jpg", "safe": False}]


@pytest.fixture(autouse=True)
def _forget():
    review_state._seen.clear()  # ids start again at 1 in every test database
    yield
    review_state._seen.clear()


def draft(slug, stream="p24", status="draft", **kw):
    return GeneratedArticle(headline=slug, slug=slug, category="Business", body_md="Text.", status=status, stream=stream, **kw)


@pytest.mark.parametrize(
    "kw, state",
    [
        ({"fact_check": PASS}, "ready"),
        ({"fact_check": PASS, "image_url": PHOTO[0]["url"], "image_candidates": PHOTO}, "photo"),
        ({"fact_check": PASS, "image_url": PHOTO[0]["url"], "image_candidates": [{**PHOTO[0], "rights_confirmed": True}]}, "ready"),
        ({"fact_check": {"verdict": "warn"}, "image_url": PHOTO[0]["url"], "image_candidates": PHOTO}, "text"),
        ({"fact_check": {"verdict": "pass", "stale": True}}, "text"),
        ({"fact_check": {"verdict": "pass", "background": ["A general sentence."]}}, "text"),
        ({"fact_check": PASS, "originality_detail": {"flagged": True}}, "text"),
        ({}, "text"),  # never checked: not ready
    ],
)
def test_state(kw, state):
    assert review_state.state_of(draft("a", **kw)) == state


def test_filter_counts_and_dashboard(api, db):
    db.add_all([
        draft("ready", fact_check=PASS),
        draft("photo", fact_check=PASS, image_url=PHOTO[0]["url"], image_candidates=PHOTO),
        draft("text", fact_check={"verdict": "fail"}),
        draft("done", status="approved", fact_check=PASS),
        draft("med", stream="medtech", fact_check=PASS),
    ])
    db.commit()
    r = api.get("/api/articles?stream=p24&status=draft&needs=photo").json()
    assert [a["headline"] for a in r["items"]] == ["photo"] and r["items"][0]["needs"] == "photo" and r["total"] == 1
    assert r["needs_counts"] == {"ready": 1, "photo": 1, "text": 1}  # the pills keep their numbers while one is on
    assert api.get("/api/articles?stream=p24&status=approved").json()["needs_counts"] == {}
    d = api.get("/api/dashboard").json()
    assert d["p24"]["needs"] == {"ready": 1, "photo": 1, "text": 1} and d["medtech"]["needs"]["ready"] == 1


def test_a_changed_draft_is_judged_again(api, db):
    a = draft("photo", fact_check=PASS, image_url=PHOTO[0]["url"], image_candidates=PHOTO)
    db.add(a)
    db.commit()
    assert review_state.counts(db, "p24")["photo"] == 1
    assert api.patch(f"/api/articles/{a.id}", json={"image_rights_confirmed": True}).status_code == 200
    db.expire_all()
    assert review_state.counts(db, "p24") == {"ready": 1, "photo": 0, "text": 0}
