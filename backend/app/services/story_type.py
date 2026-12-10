"""What a draft is about, for its badge: News, Event, Funding or Pitch competition.

Set when the draft is written:
- from a Daily desk item: its section (news / events / funding), or "pitch" when it is about a pitch competition,
- from Funding / Pitch competition / Events cards: the cards' kind,
- anything else (stories from the free sources, hand-picked articles, transcripts): guessed from the
  headline and summary, the same way the Daily desk sorts items.
The editor can change it on the Review page.
"""

from __future__ import annotations

import re

TYPES = ("news", "event", "funding", "pitch")
LABEL = {"news": "News", "event": "Event", "funding": "Funding", "pitch": "Pitch competition"}

_PITCH = re.compile(
    r"\b(pitch (?:competition|contest|night|day|off|event|fest|challenge|prize)s?|pitchfest|shark tank|"
    r"demo day|startup (?:competition|challenge|showcase)|business plan competition|"
    r"(?:innovation|venture|startup) challenge|hackathon)\b",
    re.I,
)
_PITCH_CATEGORIES = {"Pitch Competitions", "Competitions & Hackathons"}
_FROM_SECTION = {"news": "news", "events": "event", "funding": "funding"}
_FROM_CARD = {"funding": "funding", "pitch": "pitch", "event": "event"}


def is_pitch(*texts: str | None) -> bool:
    return any(t and _PITCH.search(t) for t in texts)


def from_section(section: str | None, *texts: str | None, categories: list[str] | None = None) -> str:
    """A Daily desk item's type: its section, or "pitch" when the story is about a pitch competition."""
    if is_pitch(*texts) or _PITCH_CATEGORIES & set(categories or []):
        return "pitch"
    return _FROM_SECTION.get(section or "", "news")


def from_cards(kinds: set[str]) -> str:
    """Drafts from Funding / Pitch / Events cards. A roundup mixing kinds is filed by what most readers act on:
    any funding program makes it Funding; pitch competitions alone, Pitch; events alone, Event."""
    if len(kinds) == 1:
        return _FROM_CARD.get(next(iter(kinds)), "news")
    if "funding" in kinds:
        return "funding"
    if "pitch" in kinds:
        return "pitch"
    return "event"


def guess(headline: str | None, summary: str | None = None, categories: list[str] | None = None) -> str:
    """Any other draft: sorted like a Daily desk item, from its words and potomac24.com categories."""
    from app.services import daily_desk, p24_categories

    section = p24_categories.section_for(categories or []) or daily_desk.classify({"title": headline or "", "summary": summary or ""})
    return from_section(section, headline, summary, categories=categories)
