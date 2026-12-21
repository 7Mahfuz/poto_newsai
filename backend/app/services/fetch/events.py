"""Read upcoming events from a page's schema.org JSON-LD (Eventbrite listings, most event calendars).

Event platforms render their lists with JavaScript, but they also embed the events as structured data
for search engines. That data is public, stable and far more reliable than scraping the HTML.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone

import httpx

from app.services.fetch.http import is_public_http_url, polite_get
from app.services.fetch.rss import FeedItem, normalize_image_url, strip_html

_LD_JSON = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
# Potomac24 covers Maryland, Virginia, Pennsylvania and Washington, D.C. (spreadsheet note 1).
DEFAULT_REGIONS = {"MD", "VA", "PA", "DC"}
_REGION_NAMES = {"MARYLAND": "MD", "VIRGINIA": "VA", "PENNSYLVANIA": "PA", "DISTRICT OF COLUMBIA": "DC", "WASHINGTON DC": "DC"}


def _is_event(node: dict) -> bool:
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(isinstance(x, str) and x.endswith("Event") for x in types)


def _walk(node, out: list[dict]) -> None:
    """Collect Event objects wherever they sit: top level, @graph, ItemList.itemListElement[].item."""
    if isinstance(node, list):
        for n in node:
            _walk(n, out)
    elif isinstance(node, dict):
        if _is_event(node):
            out.append(node)
            return
        for key in ("@graph", "itemListElement", "item", "event", "events", "subEvent"):
            if key in node:
                _walk(node[key], out)


def _parse_date(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = datetime.combine(date.fromisoformat(value[:10]), datetime.min.time())
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _when(d: datetime) -> str:
    # Built by hand: strftime's %-d / %-I (no zero padding) do not exist on Windows.
    text = f"{d:%A, %B} {d.day}, {d.year}"
    if d.hour or d.minute:
        text += f" at {d.hour % 12 or 12}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"
    return text


def _place(ev: dict) -> tuple[str | None, str | None, bool]:
    """(readable place, region code, online?)"""
    loc = ev.get("location")
    loc = loc[0] if isinstance(loc, list) and loc else loc
    online = "Online" in str(ev.get("eventAttendanceMode", "")) or (isinstance(loc, dict) and loc.get("@type") == "VirtualLocation")
    if not isinstance(loc, dict):
        return None, None, online
    addr = loc.get("address")
    region = None
    parts = [loc.get("name")]
    if isinstance(addr, dict):
        raw = str(addr.get("addressRegion") or "").strip().upper()
        region = _REGION_NAMES.get(raw, raw or None)
        parts += [addr.get("addressLocality"), addr.get("addressRegion")]
    elif isinstance(addr, str):
        parts.append(addr)
    place = ", ".join(dict.fromkeys(p.strip() for p in parts if isinstance(p, str) and p.strip())) or None
    return place, region, online


def parse_events(html_text: str, limit: int = 20, regions: set[str] | None = DEFAULT_REGIONS, today: date | None = None) -> list[FeedItem]:
    """Upcoming events from JSON-LD. Events outside `regions` are dropped when their region is known."""
    today = today or datetime.now(timezone.utc).date()
    found: list[dict] = []
    for block in _LD_JSON.findall(html_text):
        try:
            _walk(json.loads(block.strip()), found)
        except ValueError:
            continue
    items: list[FeedItem] = []
    seen: set[str] = set()
    for ev in found:
        url, name = ev.get("url"), strip_html(ev.get("name"))
        if not isinstance(url, str) or not name or not is_public_http_url(url) or url in seen:
            continue
        start, end = _parse_date(ev.get("startDate")), _parse_date(ev.get("endDate"))
        if (end or start) and (end or start).date() < today:
            continue  # already over
        place, region, online = _place(ev)
        if regions and region and region not in regions:
            continue
        when = _when(start) if start else None
        facts = [f"When: {when}" if when else None, f"Where: {place}" if place else ("Where: online" if online else None)]
        org = ev.get("organizer")
        if isinstance(org, dict) and org.get("name"):
            facts.append(f"Organizer: {org['name']}")
        summary = ". ".join(f for f in facts if f)
        desc = strip_html(ev.get("description"))
        if desc:
            summary = f"{summary}. {desc}" if summary else desc
        image = ev.get("image")
        image = image[0] if isinstance(image, list) and image else image
        if isinstance(image, dict):
            image = image.get("url")
        seen.add(url)
        items.append(
            FeedItem(
                url=url,
                title=name,
                summary=summary or None,
                image_url=normalize_image_url(image, url) if isinstance(image, str) else None,
                extra={
                    "event_start": start.isoformat() if start else None,
                    "event_region": region,
                    # A date with no time ("2026-12-12") is an all-day listing, not midnight UTC.
                    "event_all_day": isinstance(ev.get("startDate"), str) and len(ev["startDate"].strip()) <= 10,
                    "event_location": place or ("Online" if online else None),
                    "event_organizer": org["name"] if isinstance(org, dict) and isinstance(org.get("name"), str) else None,
                    "event_description": desc or None,
                },
            )
        )
        if len(items) >= limit:
            break
    return items


def from_event_page(
    url: str, http: httpx.Client, limit: int, regions: set[str] | None = DEFAULT_REGIONS, apify: bool = False
) -> list[FeedItem]:
    """apify=True: an events page that refuses the app is read through Apify (its scripts, with the events, kept)."""
    r = polite_get(http, url, apify=apify)
    r.raise_for_status()
    return parse_events(r.text, limit, regions)
