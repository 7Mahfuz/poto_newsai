"""The dates and links an editor needs on a draft (Review queue card and Review page).

- key dates: the application deadline and the event / pitch day of the Funding / Pitch / Events cards behind
  it, or the event's start for a Daily desk event,
- action links: how to apply, register, donate, volunteer or take part, from every source,
- reading the source pages again for drafts written before links were kept,
- the story's length in words.
"""

from __future__ import annotations

import logging
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DeskItem, GeneratedArticle, Opportunity, RawArticle, as_utc
from app.services import body_images
from app.services import links as link_tools
from app.services.opportunity_story import opportunity_id_from_url

log = logging.getLogger(__name__)

MAX_ACTION_LINKS = 5

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_BARE_URL = re.compile(r"https?://\S+")
# A word: letters or digits, joined by an apostrophe, dot, comma or hyphen ("don't", "$1.5", "1,200", "co-founder").
_WORD = re.compile(r"[^\W_]+(?:['’.,-][^\W_]+)*")


def word_count(body_md: str | None) -> int:
    """Words a reader sees in the story's body: link texts count, addresses, markdown marks and the "How to get
    involved" box don't. frontend/src/lib/words.ts counts the same way (live while editing)."""
    text = link_tools.strip_action_box(body_images.strip(body_md))
    text = _BARE_URL.sub(" ", _MD_LINK.sub(r"\1", _MD_IMAGE.sub(" ", text)))
    return len(_WORD.findall(text))


_DEADLINE = {"funding": "Apply by", "pitch": "Apply by", "event": "Register by"}
_EVENT_DAY = {"funding": "Program event", "pitch": "Pitch day", "event": "Event"}


def _iso_day(d: date) -> str:
    return d.isoformat()


def _card_dates(o: Opportunity) -> list[dict]:
    out = []
    if o.deadline and not (o.kind == "event" and o.event_date):  # an event's registration date matters only alone
        out.append({"label": _DEADLINE.get(o.kind, "Deadline"), "at": _iso_day(o.deadline), "date_only": True,
                    "kind": "deadline", "what": o.title})
    if o.event_date:
        out.append({"label": _EVENT_DAY.get(o.kind, "Event"), "at": _iso_day(o.event_date), "date_only": True,
                    "time": o.event_time, "kind": "event", "what": o.title})
    return out


def key_dates(db: Session, articles: list[GeneratedArticle]) -> dict[int, list[dict]]:
    """{article id: [{"label", "at", "date_only", "time"?, "kind": deadline | event, "what"}]}, soonest first."""
    out: dict[int, list[dict]] = {a.id: [] for a in articles}
    if not articles:
        return out
    card_ids: dict[int, list[int]] = {}
    for a in articles:
        ids = [i for i in (opportunity_id_from_url(s.url) for s in a.sources) if i is not None]
        if ids:
            card_ids[a.id] = ids
    wanted = {i for ids in card_ids.values() for i in ids}
    cards = {o.id: o for o in db.scalars(select(Opportunity).where(Opportunity.id.in_(wanted)))} if wanted else {}
    for aid, ids in card_ids.items():
        for i in dict.fromkeys(ids):
            if i in cards:
                out[aid] += _card_dates(cards[i])
    rest = [a.id for a in articles if a.id not in card_ids]
    if rest:
        for d in db.scalars(select(DeskItem).where(DeskItem.article_id.in_(rest), DeskItem.event_start.is_not(None))):
            all_day = bool((d.extra or {}).get("event_all_day"))
            start = as_utc(d.event_start)
            out[d.article_id].append({"label": "Event", "at": start.date().isoformat() if all_day else start.isoformat(),
                                      "date_only": all_day, "kind": "event", "what": d.title})
    for v in out.values():
        v.sort(key=lambda x: x["at"])
    return out


def action_links(a: GeneratedArticle) -> list[dict]:
    """How to apply, register, donate, volunteer or take part, from all the draft's sources; each address once."""
    seen: set[str] = set()
    out = []
    for s in a.sources:
        for x in link_tools.action_links(s.links):
            if x["url"] not in seen:
                seen.add(x["url"])
                out.append(x)
    return out[:MAX_ACTION_LINKS]


def link_count(a: GeneratedArticle) -> int:
    """Every link an editor can open: the source pages themselves and the links found in them."""
    pages = {s.url for s in a.sources if s.url.startswith("http")}
    found = {x["url"] for s in a.sources for x in s.links or []}
    return len(pages | found)


def readable(s: RawArticle) -> bool:
    """A source page we can read again for its links (not a card, transcript or social post)."""
    from app.services import social_posts

    return s.url.startswith("http") and not social_posts.platform_of(s.url)


def read_links(db: Session, a: GeneratedArticle) -> dict:
    """Read the draft's source pages again and keep the links and photos in them. {"read", "failed"}."""
    from app.services.extract import fetch_and_extract
    from app.services.fetch.http import client

    stats = {"read": 0, "failed": 0}
    with client() as http:
        for s in a.sources:
            if not readable(s):
                continue
            try:
                doc = fetch_and_extract(s.url, http, apify=True)
            except Exception as e:  # noqa: BLE001 - reported as a count; the other pages still get read
                log.info("Links: couldn't read %s (%s)", s.url, e)
                stats["failed"] += 1
                continue
            s.links = (doc.links if doc else []) or []
            s.images = doc.images if doc else s.images or []
            s.image_url = s.image_url or (doc.image_url if doc else None)
            stats["read"] += 1
    db.commit()
    return stats


def post_links_from_text(a: GeneratedArticle) -> int:
    """Social media post sources stored before their links were kept: read the links from the post's text
    (its addresses are in it). The number of sources given links."""
    from app.services import social_posts

    n = 0
    for s in a.sources:
        if s.links is None and social_posts.platform_of(s.url):
            urls = [u.rstrip(".,;:!?…") for u in link_tools._POST_URL.findall(s.text or "")]
            s.links = link_tools.text_links(s.text or "", [u for u in urls if not social_posts.platform_of(u)])
            n += 1
    return n


def needs_links(a: GeneratedArticle) -> bool:
    """A source page whose links were never read (drafts written before links were kept)."""
    return any(readable(s) and s.links is None for s in a.sources)
