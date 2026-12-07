"""Upcoming events from an iCalendar (.ics) feed: Luma calendars, WordPress "The Events Calendar" sites
(`/events/?ical=1`), Google Calendar public links and most event platforms' "subscribe" links.

Many event pages are hard to read (JavaScript, or blocked), while their calendar file is plain text meant
for machines. Only the fields news needs are parsed (no recurrence expansion), so no extra library.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.services.fetch.http import polite_get
from app.services.fetch.rss import FeedItem

_STATES = {
    "MD": ("maryland", ", md"), "VA": ("virginia", ", va"), "PA": ("pennsylvania", ", pa"),
    "DC": ("washington, dc", "washington, d.c.", ", dc", "district of columbia"),
}
_URL = re.compile(r"https?://[^\s<>\"]+")


def _unfold(text: str) -> list[str]:
    """RFC 5545 folds long lines: a line starting with a space or tab continues the previous one."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def _when(value: str, params: dict[str, str]) -> datetime | None:
    v = value.strip()
    try:
        if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
            d = datetime.strptime(v[:8], "%Y%m%d")
            return d.replace(tzinfo=timezone.utc)  # all-day: midnight UTC, shown as that calendar day
        if v.endswith("Z"):
            return datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        naive = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    try:
        tz = ZoneInfo(params["TZID"].strip('"')) if params.get("TZID") else ZoneInfo("America/New_York")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("America/New_York")  # Potomac24's region; better than guessing UTC
    return naive.replace(tzinfo=tz)


def _region(location: str) -> str | None:
    loc = location.lower()
    return next((st for st, needles in _STATES.items() if any(n in loc for n in needles)), None)


def parse_ics(
    text: str, base_url: str, limit: int = 20, regions: set[str] | None = None, now: datetime | None = None
) -> list[FeedItem]:
    """Events that haven't ended yet, soonest first. With `regions`, only events located there."""
    now = now or datetime.now(timezone.utc)
    events: list[dict] = []
    cur: dict | None = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, *rest = head.split(";")
        params = dict(p.split("=", 1) for p in rest if "=" in p)
        name = name.upper()
        if name in ("DTSTART", "DTEND"):
            cur[name] = _when(value, params)
            if name == "DTSTART":
                cur["ALL_DAY"] = params.get("VALUE") == "DATE" or bool(re.fullmatch(r"\d{8}", value.strip()))
        elif name in ("SUMMARY", "DESCRIPTION", "LOCATION", "URL", "UID", "STATUS"):
            cur[name] = _unescape(value)

    items = []
    for ev in events:
        start, title = ev.get("DTSTART"), ev.get("SUMMARY")
        if not start or not title or ev.get("STATUS", "").upper() == "CANCELLED":
            continue
        end = ev.get("DTEND") or start + timedelta(hours=2)
        if end < now:
            continue
        location = ev.get("LOCATION", "")
        region = _region(location)
        if regions and region not in regions:
            continue
        desc = ev.get("DESCRIPTION", "")
        found = _URL.search(desc) or _URL.search(location)
        link = ev.get("URL") or (found.group(0) if found else None)
        uid = ev.get("UID") or f"{title}-{start.isoformat()}"
        summary = " · ".join(p for p in (location, desc[:600]) if p) or None
        items.append((start, FeedItem(
            url=link or f"{base_url}#{uid}",
            title=title,
            summary=summary,
            extra={
                "event_start": start.isoformat(),
                "event_region": region,
                "event_location": location or None,
                "event_all_day": bool(ev.get("ALL_DAY")),
                "event_description": desc[:1500] or None,
            },
        )))
    items.sort(key=lambda x: x[0])
    return [i for _, i in items[:limit]]


def from_calendar(url: str, http: httpx.Client, limit: int, regions: set[str] | None = None) -> list[FeedItem]:
    r = polite_get(http, url)
    r.raise_for_status()
    text = r.text
    if "BEGIN:VCALENDAR" not in text[:2000]:
        raise ValueError("URL did not return an iCalendar (.ics) file")
    return parse_ics(text, str(r.url), limit, regions)

