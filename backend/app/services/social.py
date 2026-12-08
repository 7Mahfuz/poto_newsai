"""One-click social pack: an article -> LinkedIn post, X thread, newsletter blurb, Instagram caption and carousel cards.

The AI only re-uses what the article says (the prompt forbids new facts), and the result is checked here too:
X posts are kept within 280 characters, quotes on cards must appear in the article, and empty pieces are dropped.
The pack is stored on the article, so the editor's edits stay and nobody pays for the same pack twice.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import GeneratedArticle
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active

X_LIMIT = 280
CARD_KINDS = {"hook", "fact", "number", "quote", "next"}
LINK_TOKEN = "{link}"


def _s(v, limit: int) -> str:
    return re.sub(r"[ \t]+", " ", str(v or "")).strip()[:limit]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _fit_x(post: str) -> str:
    """X counts a link as 23 characters; we count the {link} placeholder the same way."""
    post = post.strip()
    budget = X_LIMIT - (23 - len(LINK_TOKEN) if LINK_TOKEN in post else 0)
    if len(post) <= budget:
        return post
    cut = post[: budget - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def clean_pack(data: dict, article: GeneratedArticle) -> dict:
    body = _norm(f"{article.headline} {article.dek or ''} {article.body_md}")
    cards = []
    for c in data.get("cards") or []:
        if not isinstance(c, dict):
            continue
        kind = str(c.get("kind") or "fact").lower()
        card = {
            "kind": kind if kind in CARD_KINDS else "fact",
            "title": _s(c.get("title"), 80),
            "text": _s(c.get("text"), 220),
            "big": _s(c.get("big"), 24),
            "credit": _s(c.get("credit"), 80),
        }
        if card["kind"] == "quote" and card["text"] and _norm(card["text"].strip('"“” ')) not in body:
            # A quote the article doesn't contain word for word becomes a plain fact card, without quote marks.
            card["kind"], card["credit"] = "fact", ""
        if card["title"] or card["text"]:
            cards.append(card)
    newsletter = data.get("newsletter") if isinstance(data.get("newsletter"), dict) else {}
    tags = []
    for t in data.get("hashtags") or []:
        t = "#" + re.sub(r"[^A-Za-z0-9_]", "", str(t))
        if len(t) > 2 and t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    pack = {
        "linkedin": _s(data.get("linkedin"), 3000).replace(" \n", "\n"),
        "x_thread": [_fit_x(str(p)) for p in (data.get("x_thread") or []) if str(p).strip()][:6],
        "newsletter": {"headline": _s(newsletter.get("headline"), 120), "blurb": _s(newsletter.get("blurb"), 900)},
        "instagram_caption": str(data.get("instagram_caption") or "").strip()[:2200],
        "cards": cards[:6],
        "hashtags": tags[:10],
    }
    if not (pack["linkedin"] or pack["x_thread"] or pack["cards"]):
        raise LLMError("The AI returned an empty social pack")
    return pack


def build(db: Session, article: GeneratedArticle, note: str | None = None) -> dict:
    prompt = get_active(db, "social_pack")
    user = (
        f"HEADLINE: {article.headline}\nDEK: {article.dek or ''}\nCATEGORY: {article.category}\n"
        f"TAGS: {', '.join(article.tags or [])}\n\nARTICLE:\n{article.body_md}"
    )
    if note and note.strip():
        user += f"\n\nEDITOR NOTE (tone, audience, focus; never a reason to add facts): {note.strip()[:500]}"
    data, model = get_router().complete_json("social_pack", prompt.system, user)
    pack = clean_pack(data, article)
    pack["model"] = model
    pack["prompt_version"] = prompt.version
    pack["created_at"] = datetime.now(timezone.utc).isoformat()
    pack["edited"] = False
    article.social_pack = pack
    db.commit()
    return pack


def save_edits(db: Session, article: GeneratedArticle, edits: dict) -> dict:
    """The editor changed some pieces by hand: keep them (re-fitting X posts)."""
    pack = dict(article.social_pack or {})
    if not pack:
        raise ValueError("Make the social pack first.")
    for key in ("linkedin", "instagram_caption"):
        if key in edits and edits[key] is not None:
            pack[key] = str(edits[key])[:3000]
    if edits.get("x_thread") is not None:
        pack["x_thread"] = [_fit_x(str(p)) for p in edits["x_thread"] if str(p).strip()][:6]
    if edits.get("newsletter") is not None:
        n = edits["newsletter"]
        pack["newsletter"] = {"headline": _s(n.get("headline"), 120), "blurb": _s(n.get("blurb"), 900)}
    if edits.get("cards") is not None:
        pack["cards"] = clean_pack({"cards": edits["cards"], "linkedin": "x"}, article)["cards"]
    pack["edited"] = True
    article.social_pack = pack
    db.commit()
    return pack
