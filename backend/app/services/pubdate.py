"""Find when a source article was published when its feed and page metadata did not say.

`from_text` reads the date the page prints in plain text ("Published Dec. 9, 2026 at 3:15 p.m.").
`parse_ai` reads the value the AI fact sheet returns for the same question. Both read times as
Eastern (the newsroom's sources are local). A date with no time is stored as midnight Eastern, which
the UI shows as a date rather than "N hours ago".
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo

    EASTERN = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001 - no time zone data on this machine
    EASTERN = timezone(timedelta(hours=-5), "ET")

MAX_AGE = timedelta(days=3 * 365)

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH = r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_TIME = r"(?P<h>\d{1,2})(?::(?P<mi>\d{2}))?\s*(?P<ap>[ap])\.?\s*m\b\.?"
_TIME24 = r"(?P<h>\d{1,2}):(?P<mi>\d{2})\b"
_DATE_RES = [
    re.compile(_MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>20\d{2})\b", re.I),
    re.compile(r"\b(?P<d>\d{1,2})\s+" + _MONTH + r",?\s+(?P<y>20\d{2})\b", re.I),
    re.compile(r"\b(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>20\d{2})\b"),
    re.compile(r"\b(?P<y>20\d{2})-(?P<m>\d{2})-(?P<d>\d{2})(?!\d)"),
]
# A time right after the date ("Dec 9, 2026 at 3:15 pm", "2026-12-09T15:15") or right before it ("3:15 PM, Dec 9, 2026").
_AFTER = re.compile(r"^(?:\s*(?:,|at|@|-|–|—|\||/|T)\s*|\s+)(?:" + _TIME + r")", re.I)
_AFTER24 = re.compile(r"^(?:\s*(?:,|at|@|-|–|—|\||T)\s*|\s+)(?:" + _TIME24 + r")", re.I)
_BEFORE = re.compile(_TIME + r"\s*(?:[A-Z]{2,4}\s*)?(?:,|on|-|–|—|\|)?\s*$", re.I)
_KEYWORD = re.compile(r"\b(published|posted|updated|last modified|first published|date)\b[^\n]{0,25}$", re.I)


def _clock(m: re.Match) -> tuple[int, int] | None:
    h, mi = int(m.group("h")), int(m.group("mi") or 0)
    ap = (m.groupdict().get("ap") or "").lower()
    if ap:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap == "p" else 0)
    if h > 23 or mi > 59:
        return None
    return h, mi


def _plausible(when: datetime, now: datetime) -> bool:
    return now - MAX_AGE <= when <= now + timedelta(hours=1)


def _candidates(text: str, now: datetime):
    for rx in _DATE_RES:
        for m in rx.finditer(text):
            g = m.groupdict()
            try:
                month = _MONTHS[g["mon"][:3].lower()] if g.get("mon") else int(g["m"])
                day = date(int(g["y"]), month, int(g["d"]))
            except (ValueError, KeyError):
                continue
            clock = None
            tail = text[m.end(): m.end() + 30]
            for rx_t in (_AFTER, _AFTER24):
                t = rx_t.match(tail)
                if t and (clock := _clock(t)):
                    break
            if clock is None and (t := _BEFORE.search(text[max(0, m.start() - 30): m.start()])):
                clock = _clock(t)
            h, mi = clock or (0, 0)
            when = datetime(day.year, day.month, day.day, h, mi, tzinfo=EASTERN).astimezone(timezone.utc)
            if not _plausible(when, now):
                continue
            keyword = _KEYWORD.search(text[max(0, m.start() - 60): m.start()])
            yield m.start(), when, clock is not None, (keyword.group(1).lower() if keyword else None)


def from_text(text: str | None, now: datetime | None = None) -> datetime | None:
    """The publish time printed in an article's plain text, or None.

    Trusted: a date labelled "Published/Posted/Updated …" near the top, or a dateline in the first
    few lines. Dates deeper in the story are usually about events, so they are ignored."""
    if not text:
        return None
    now = now or datetime.now(timezone.utc)
    found = sorted(_candidates(text[:3000], now), key=lambda c: c[0])
    labelled = [c for c in found if c[3]]
    # Prefer the original publish line over an "Updated" line.
    for c in labelled:
        if c[3] != "updated":
            return c[1]
    if labelled:
        return labelled[0][1]
    top = [c for c in found if c[0] < 300]
    return top[0][1] if top else None


def has_time(when: datetime | None) -> bool:
    """False for a date-only value (stored as midnight Eastern)."""
    if when is None:
        return False
    local = when.astimezone(EASTERN)
    return (local.hour, local.minute) != (0, 0)


def date_only(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=EASTERN).astimezone(timezone.utc)


def parse_ai(value, now: datetime | None = None) -> datetime | None:
    """The AI's "published_at" answer (ISO 8601, local time unless it carries an offset), or None."""
    if not value or not isinstance(value, str):
        return None
    value = value.strip().replace("Z", "+00:00")
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=EASTERN)
    when = when.astimezone(timezone.utc)
    return when if _plausible(when, now or datetime.now(timezone.utc)) else None


def better(current: datetime | None, found: datetime | None) -> datetime | None:
    """Keep `current` unless `found` fills it in, or adds a time of day to the same date."""
    if found is None:
        return current
    if current is None:
        return found
    if not has_time(current) and has_time(found) and current.astimezone(EASTERN).date() == found.astimezone(EASTERN).date():
        return found
    return current
