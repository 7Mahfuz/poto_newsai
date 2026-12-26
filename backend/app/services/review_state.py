"""What each draft still needs before it can be approved: the label on the review cards, the review page's "Needs"
filter and the dashboard's numbers.

ready: nothing open. photo: only the rights to a picture are unconfirmed. text: the fact check or the wording needs a look."""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.models import GeneratedArticle
from app.services import editorial

READY, PHOTO, TEXT = "ready", "photo", "text"
STATES = (READY, PHOTO, TEXT)

# article id -> (updated_at, state). Judging a draft reads its text, checks and pictures (large columns), so only
# drafts changed since the last look are read again.
_seen: dict[int, tuple] = {}


def state_of(a: GeneratedArticle) -> str:
    fc = a.fact_check or {}
    risks = editorial.review_risks(a)
    if fc.get("verdict") != "pass" or fc.get("background") or any(r != editorial.IMAGE_RIGHTS for r in risks):
        return TEXT
    return PHOTO if risks else READY


def draft_states(db: Session, stream: str | None = None) -> dict[int, str]:
    """The state of every draft waiting in review (of one news list)."""
    stmt = select(GeneratedArticle.id, GeneratedArticle.updated_at).where(GeneratedArticle.status == "draft")
    if stream:
        stmt = stmt.where(GeneratedArticle.stream == stream)
    now = dict(db.execute(stmt).all())
    stale = [i for i, at in now.items() if i not in _seen or _seen[i][0] != at]
    G = GeneratedArticle
    for k in range(0, len(stale), 200):
        rows = db.scalars(
            select(G).where(G.id.in_(stale[k : k + 200]))
            .options(load_only(G.id, G.updated_at, G.body_md, G.image_url, G.image_candidates, G.fact_check, G.originality_detail))
        ).all()
        for a in rows:
            _seen[a.id] = (now[a.id], state_of(a))
    if len(_seen) > 5000:  # decided and deleted drafts pile up slowly
        for i in [i for i in _seen if i not in now]:
            _seen.pop(i, None)
    return {i: _seen[i][1] for i in now if i in _seen}


def counts(db: Session, stream: str) -> dict[str, int]:
    c = Counter(draft_states(db, stream).values())
    return {s: c[s] for s in STATES}
