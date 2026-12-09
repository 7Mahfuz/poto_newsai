"""Funding / pitch competition / event cards -> a news draft in the Review queue.

One card makes a story about that program; several make one roundup ("Five Maryland grants closing this
month"). Each card is stored as a "manual" raw article under an internal source, with a fact sheet built
straight from the card's fields (no AI reading step: an editor already checked them when approving the
card). The normal writer chain then runs unchanged: original article -> originality check -> fact check
-> images. Only approved cards that are still open can be used, so a story never sends readers to a
closed program or to details nobody checked.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GeneratedArticle, GeneratedArticleSource, Opportunity, RawArticle, Source
from app.services.opportunities import closes_on, is_closed
from app.services.writer import generate_from_sources

INTERNAL_SOURCE_URL = "internal://opportunities"
INTERNAL_SOURCE_NAME = "Funding & pitch listings"
MAX_CARDS = 8
KIND_WORD = {"funding": "funding program", "pitch": "pitch competition", "event": "event"}


class StoryError(ValueError):
    """These cards can't be written up as they are. The message is for the editor."""


def _day(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def card_url_prefix(opportunity_id: int) -> str:
    return f"{INTERNAL_SOURCE_URL}/{opportunity_id}/"


def opportunity_id_from_url(url: str) -> int | None:
    if not url.startswith(INTERNAL_SOURCE_URL + "/"):
        return None
    head = url[len(INTERNAL_SOURCE_URL) + 1 :].split("/", 1)[0]
    return int(head) if head.isdigit() else None


def is_card_source(url: str) -> bool:
    return opportunity_id_from_url(url) is not None


def event_fact_lines(o: Opportunity) -> list[str]:
    lines = [f'"{o.title}" is an upcoming event' + (f" run by {o.organizer}." if o.organizer else ".")]
    if o.event_date:
        lines.append(f"It takes place on {_day(o.event_date)}" + (f", starting at {o.event_time}." if o.event_time else "."))
    if o.location:
        lines.append(f"Where: {o.location}.")
    if o.region:
        lines.append(f"Region: {o.region}.")
    if o.amount:
        lines.append(f"Cost to attend: {o.amount}.")
    if o.deadline:
        lines.append(f"Registration closes on {_day(o.deadline)}.")
    if o.eligibility:
        lines.append(f"Who it is for: {o.eligibility}")
    if o.summary:
        lines.append(o.summary)
    if o.details:
        lines.append(o.details)
    if o.apply_url:
        lines.append(f"Register at: {o.apply_url}")
    elif o.source_url:
        lines.append(f"More information: {o.source_url}")
    return lines


def fact_lines(o: Opportunity) -> list[str]:
    """Every fact on the card, one plain sentence each: the only facts the writer may use."""
    if o.kind == "event":
        return event_fact_lines(o)
    what = KIND_WORD.get(o.kind, "opportunity")
    lines = [f'"{o.title}" is a {what}' + (f" run by {o.organizer}." if o.organizer else ".")]
    if o.amount:
        lines.append(f"{'Prize' if o.kind == 'pitch' else 'Funding'}: {o.amount}.")
    if o.deadline:
        lines.append(f"The application deadline is {_day(o.deadline)}.")
    if o.event_date:
        lines.append(f"The {'pitch event' if o.kind == 'pitch' else 'program event'} takes place on {_day(o.event_date)}.")
    if not o.deadline and not o.event_date:
        lines.append("No application deadline is stated.")
    if o.location:
        lines.append(f"Location: {o.location}.")
    if o.region:
        lines.append(f"Open to applicants in: {o.region}.")
    if o.eligibility:
        lines.append(f"Who can apply: {o.eligibility}")
    if o.summary:
        lines.append(o.summary)
    if o.details:
        lines.append(o.details)
    if o.apply_url:
        lines.append(f"Apply at: {o.apply_url}")
    elif o.source_url:
        lines.append(f"More information: {o.source_url}")
    return lines


def fact_sheet(o: Opportunity) -> dict:
    return {
        "headline_topic": o.title,
        "who": [o.organizer] if o.organizer else [],
        "where": o.location or o.region,
        "when": (_day(o.event_date) if o.kind == "event" and o.event_date else _day(o.deadline) if o.deadline else None),
        "facts": fact_lines(o),
        "quotes": [],
        "category": "Business",
        "_model": "from the card",
        "_prompt": "opportunity card",
    }


def internal_source(db: Session) -> Source:
    src = db.scalar(select(Source).where(Source.url == INTERNAL_SOURCE_URL))
    if src is None:
        src = Source(name=INTERNAL_SOURCE_NAME, type="manual", url=INTERNAL_SOURCE_URL, active=False, category="Business")
        db.add(src)
        db.flush()
    return src


def load_cards(db: Session, ids: list[int], today: date | None = None) -> list[Opportunity]:
    """The cards, in the order given, after checking each can be written up."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise StoryError("Pick at least one card.")
    if len(ids) > MAX_CARDS:
        raise StoryError(f"A story can cover at most {MAX_CARDS} cards. Untick some and try again.")
    found = {o.id: o for o in db.scalars(select(Opportunity).where(Opportunity.id.in_(ids)))}
    if len(found) < len(ids):
        raise StoryError("Some of these cards were deleted. Refresh the page and pick again.")
    cards = [found[i] for i in ids]
    not_live = [o.title for o in cards if o.status != "approved"]
    if not_live:
        raise StoryError(f"Approve these first, so the story only uses checked details: {'; '.join(not_live[:3])}")
    closed = [o.title for o in cards if is_closed(o, today)]
    if closed:
        what = "are already over, so a story would send readers to a past event" if all(o.kind == "event" for o in cards) else (
            "have already closed, so a story would send readers to a closed program"
        )
        raise StoryError(f"These {what}: {'; '.join(closed[:3])}")
    return cards


def writer_prompt_for(kinds: set[str]) -> str:
    """Events have their own writer (when, where, how to register); funding and pitch share one."""
    return "event_writer" if kinds == {"event"} else "opportunity_writer"


def roundup_note(count: int, kinds: set[str], style_note: str | None) -> str | None:
    """For several cards, tell the writer it is a roundup; one card needs no extra instruction."""
    if count < 2:
        return style_note
    if kinds == {"event"}:
        roundup = (
            f"This is a ROUNDUP of {count} upcoming events: one short section per event (## subhead with its name), "
            "soonest first, each saying when and where it is and ending with how to register."
        )
        return f"{roundup} {style_note}" if style_note else roundup
    what = "pitch competitions" if kinds == {"pitch"} else "funding programs" if kinds == {"funding"} else "funding programs and pitch competitions"
    roundup = (
        f"This is a ROUNDUP of {count} {what}: one short section per program (## subhead with its name), "
        "soonest deadline first, each ending with how to apply."
    )
    return f"{roundup} {style_note}" if style_note else roundup


def card_kinds(db: Session, sources: list[RawArticle]) -> set[str]:
    ids = [i for i in (opportunity_id_from_url(a.url) for a in sources) if i is not None]
    return set(db.scalars(select(Opportunity.kind).where(Opportunity.id.in_(ids)))) if ids else set()


def regenerate_note(db: Session, sources: list[RawArticle], style_note: str | None) -> str | None:
    """The same roundup instruction when an editor rewrites a draft made from cards."""
    return roundup_note(len(sources), card_kinds(db, sources), style_note)


def regenerate_prompt(db: Session, sources: list[RawArticle]) -> str:
    """The same writer prompt when an editor rewrites a draft made from cards."""
    return writer_prompt_for(card_kinds(db, sources))


def card_image(o: Opportunity) -> dict | None:
    """The card's picture as a candidate. Only one the editor uploaded is treated as cleared for use."""
    if not o.image_url:
        return None
    uploaded = "/api/uploads/" in o.image_url
    return {
        "url": o.image_url,
        "thumb": o.image_url,
        "credit": o.image_credit or ("Photo provided to Potomac24" if uploaded else f"Photo: {o.organizer or 'the organizer'}"),
        **({} if uploaded or not o.organizer else {"outlet": o.organizer}),
        "caption": o.title,
        "link": o.source_url or o.image_url,
        "provider": "upload" if uploaded else "listing",
        "license": "Provided to Potomac24" if uploaded else ("From the event's page: check you may use it" if o.kind == "event" else "From the program's page: check you may use it"),
        "safe": uploaded,
    }


def draft_from_cards(db: Session, ids: list[int], *, style_note: str | None = None) -> GeneratedArticle:
    cards = load_cards(db, ids)
    cards.sort(key=lambda o: (closes_on(o) or date.max, o.id))  # roundups read soonest-closing (or soonest event) first
    src = internal_source(db)
    batch = uuid.uuid4().hex[:12]
    sources: list[RawArticle] = []
    for o in cards:
        a = RawArticle(
            source_id=src.id,
            url=f"{card_url_prefix(o.id)}{batch}",
            title=o.title,
            author=o.organizer,
            text="\n".join(fact_lines(o)),
            image_url=o.image_url,
            status="manual",
            facts=fact_sheet(o),
        )
        a.source = src
        db.add(a)
        sources.append(a)
    db.flush()
    images = [img for img in (card_image(o) for o in cards) if img]
    return generate_from_sources(
        db,
        sources,
        style_note=roundup_note(len(cards), {o.kind for o in cards}, style_note),
        writer_prompt=writer_prompt_for({o.kind for o in cards}),
        provided_images=images,
    )


def stories_by_card(db: Session, ids: list[int]) -> dict[int, list[dict]]:
    """Drafts already written from each card, newest first: {card id: [{id, headline, status}]}."""
    if not ids:
        return {}
    rows = db.execute(
        select(RawArticle.url, GeneratedArticle.id, GeneratedArticle.headline, GeneratedArticle.status)
        .join(GeneratedArticleSource, GeneratedArticleSource.raw_article_id == RawArticle.id)
        .join(GeneratedArticle, GeneratedArticle.id == GeneratedArticleSource.generated_article_id)
        .where(RawArticle.url.like(INTERNAL_SOURCE_URL + "/%"))
        .order_by(GeneratedArticle.id.desc())
    ).all()
    wanted = set(ids)
    out: dict[int, list[dict]] = {}
    for url, gid, headline, status in rows:
        oid = opportunity_id_from_url(url)
        if oid in wanted and all(s["id"] != gid for s in out.get(oid, [])):
            out.setdefault(oid, []).append({"id": gid, "headline": headline, "status": status})
    return out
