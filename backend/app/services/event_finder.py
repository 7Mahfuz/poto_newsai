"""Events page: upcoming events from event listings, for the "Find new" search.

Where they come from:
  * the Potomac24 organizations' event feeds (the editable source list: every feed on the "events" channel or
    of type events/calendar, e.g. Eventbrite's regional business pages, My NEXT Raise's event pages);
  * a few free public listings that aren't tied to one organization (Meetup and Eventbrite pages for the
    region), in EXTRA_FEEDS.

Listings with structured data (schema.org JSON-LD or an .ics calendar) already give the name, day, time,
place and link, so no page is read. Those listings are noisy (passive-income seminars, kids' classes), so
one batched AI call screens them for relevance; the kept ones are saved as "To review", the dropped ones are
remembered so they don't come back. Listing items without a date (an organization's /events/ pages) are
handed back as pages for the normal AI reader.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session

from app.models import Opportunity
from app.services import potomac24_list
from app.services.fetch.http import Blocked
from app.services.llm.router import LLMError, get_router
from app.services.opportunities import REGION_CODES, Candidate, _norm, _text, clean_region, clean_url, event_key, image_credit_for
from app.services.prompts_store import get_active
from app.services.sources import fetch_source

EASTERN = ZoneInfo("America/New_York")  # Potomac24's region
# Listing platforms rather than local organizations: their events must be located in the region, because
# Meetup also lists online events from anywhere ("Boston Python User Group").
PLATFORMS = {"Eventbrite", "AllEvents", "Meetup"}
PER_FEED_LIMIT = 30
SCREEN_LIMIT = 40  # most listed events the AI screens in one search; the rest wait for the next search
SCREEN_BATCH = 20
WORKERS = 4

# Free public listings for the region, beyond the Potomac24 organizations' own feeds. Meetup's search pages
# and Eventbrite's city pages carry schema.org event data. Category 546 is Technology, 405 Career & Business.
EXTRA_FEEDS: list[dict] = [
    {"label": "Meetup: Baltimore tech", "type": "events", "url": "https://www.meetup.com/find/?location=us--md--Baltimore&source=EVENTS&categoryId=546"},
    {"label": "Meetup: Baltimore business", "type": "events", "url": "https://www.meetup.com/find/?location=us--md--Baltimore&source=EVENTS&categoryId=405"},
    {"label": "Meetup: Washington DC tech", "type": "events", "url": "https://www.meetup.com/find/?location=us--dc--Washington&source=EVENTS&categoryId=546"},
    {"label": "Meetup: Washington DC business", "type": "events", "url": "https://www.meetup.com/find/?location=us--dc--Washington&source=EVENTS&categoryId=405"},
    {"label": "Meetup: Philadelphia business", "type": "events", "url": "https://www.meetup.com/find/?location=us--pa--Philadelphia&source=EVENTS&categoryId=405"},
    {"label": "Meetup: Philadelphia tech", "type": "events", "url": "https://www.meetup.com/find/?location=us--pa--Philadelphia&source=EVENTS&categoryId=546"},
    {"label": "Meetup: Pittsburgh business", "type": "events", "url": "https://www.meetup.com/find/?location=us--pa--Pittsburgh&source=EVENTS&categoryId=405"},
    {"label": "Meetup: Richmond business", "type": "events", "url": "https://www.meetup.com/find/?location=us--va--Richmond&source=EVENTS&categoryId=405"},
    {"label": "Eventbrite: Bethesda business", "type": "events", "url": "https://www.eventbrite.com/d/md--bethesda/business--events/"},
    {"label": "Eventbrite: Fairfax business", "type": "events", "url": "https://www.eventbrite.com/d/va--fairfax/business--events/"},
    {"label": "Eventbrite: Richmond business", "type": "events", "url": "https://www.eventbrite.com/d/va--richmond/business--events/"},
    {"label": "Eventbrite: Pittsburgh business", "type": "events", "url": "https://www.eventbrite.com/d/pa--pittsburgh/business--events/"},
    {"label": "Eventbrite: Washington DC startups", "type": "events", "url": "https://www.eventbrite.com/d/dc--washington/startup/"},
    {"label": "Eventbrite: Philadelphia startups", "type": "events", "url": "https://www.eventbrite.com/d/pa--philadelphia/startup/"},
]


@dataclass
class Listed:
    """One event from a listing, with the facts the listing gave."""

    url: str
    title: str
    start: datetime
    all_day: bool = False
    description: str | None = None
    organizer: str | None = None
    location: str | None = None
    region: str | None = None
    image_url: str | None = None
    listing: str = ""
    local: bool = False  # from a Potomac24 organization's own feed, not a listing platform


@dataclass
class ListingsResult:
    added: list[Opportunity] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)  # links the AI screened out (remember them)
    pages: list[Candidate] = field(default_factory=list)  # undated listing items, for the AI page reader
    handled: set[str] = field(default_factory=set)  # normalized links dealt with here, so they aren't read twice
    screened: int = 0
    known: int = 0
    waiting: int = 0
    errors: list[str] = field(default_factory=list)


def event_feeds(db: Session) -> list[dict]:
    """Every event feed in the Potomac24 list, then the extra public listings (without repeats)."""
    feeds: list[dict] = []
    for org in potomac24_list.load(db).get("organizations", []):
        for f in org.get("feeds", []):
            if f.get("channel") == "events" or f.get("type") in ("events", "calendar"):
                feeds.append({**f, "label": f.get("label") or org["name"], "org_name": org["name"]})
    have = {_norm(f["url"]) for f in feeds}
    feeds += [f for f in EXTRA_FEEDS if _norm(f["url"]) not in have]
    return feeds


def day_and_time(start: datetime, all_day: bool) -> tuple[date, str | None]:
    """The event's day and start time in Eastern time ("6:30 PM"). An all-day listing has no time."""
    if all_day:
        return start.date(), None
    local = start.astimezone(EASTERN) if start.tzinfo else start
    return local.date(), f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def _start(extra: dict) -> datetime | None:
    raw = (extra or {}).get("event_start")
    if not raw:
        return None
    try:
        d = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _read(feed: dict, http: httpx.Client) -> tuple[dict, list, str | None]:
    try:
        res = fetch_source(type=feed["type"], url=feed["url"], limit=PER_FEED_LIMIT, selectors=feed.get("selectors"), http=http)
    except Blocked:
        return feed, [], "blocks automated reading right now"
    except httpx.TimeoutException:
        return feed, [], "took too long to answer"
    except Exception as e:  # noqa: BLE001 - one broken listing must not stop the others
        return feed, [], f"couldn't be read ({type(e).__name__})"
    return feed, res.items, None


def read_listings(feeds: list[dict], http: httpx.Client) -> tuple[list[Listed], list[Candidate], list[str]]:
    """(dated events, undated listing pages, readable errors)."""
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(lambda f: _read(f, http), feeds))
    events: list[Listed] = []
    pages: list[Candidate] = []
    failed: list[str] = []
    for feed, items, error in results:
        if error:
            failed.append(f"{feed['label']} {error}")
            continue
        for i in items:
            extra = i.extra or {}
            start = _start(extra)
            if start is None:
                pages.append(Candidate(url=i.url, title=i.title, summary=i.summary, image_url=i.image_url, origin="event listing"))
                continue
            events.append(Listed(
                url=i.url,
                title=i.title,
                start=start,
                all_day=bool(extra.get("event_all_day")),
                description=extra.get("event_description") or i.summary,
                organizer=extra.get("event_organizer") or (feed.get("org_name") if feed.get("org_name") not in ("Eventbrite", None) else None),
                location=extra.get("event_location"),
                region=extra.get("event_region"),
                image_url=i.image_url,
                listing=feed["label"],
                local=bool(feed.get("org_name")) and feed.get("org_name") not in PLATFORMS,
            ))
    errors = []
    if failed:
        shown = "; ".join(failed[:3]) + (f"; and {len(failed) - 3} more" if len(failed) > 3 else "")
        errors.append(f"{len(failed)} of {len(feeds)} event listings couldn't be read this time: {shown}.")
    return events, pages, errors


def screen(db: Session, events: list[Listed]) -> tuple[dict[int, bool], str | None, str | None]:
    """Ask the AI which events matter to Potomac24 readers: ({index: keep}, model, error).
    An event the AI didn't decide on is left out of the answer, so it is tried again next time."""
    system = get_active(db, "event_filter").system
    decisions: dict[int, bool] = {}
    model: str | None = None
    error: str | None = None
    router = get_router()
    for start in range(0, len(events), SCREEN_BATCH):
        batch = list(enumerate(events))[start : start + SCREEN_BATCH]
        user = json.dumps([
            {
                "id": n,
                "title": e.title,
                "organizer": e.organizer,
                "where": e.location,
                "description": (e.description or "")[:400],
            }
            for n, e in batch
        ], ensure_ascii=False)
        try:
            data, model = router.complete_json("event_filter", system, f"EVENTS:\n{user}")
        except LLMError as ex:
            error = str(ex)
            continue
        wanted = {n for n, _ in batch}
        for d in data.get("decisions") or []:
            if isinstance(d, dict) and isinstance(d.get("id"), int) and d["id"] in wanted and isinstance(d.get("keep"), bool):
                decisions[d["id"]] = d["keep"]
    return decisions, model, error


def _summary(description: str | None) -> str | None:
    text = _text(description, 2000)
    if not text:
        return None
    if len(text) <= 400:
        return text
    cut = text[:400]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > 120 else cut.rstrip() + "…"


def to_opportunity(e: Listed, model: str | None) -> Opportunity:
    day, time = day_and_time(e.start, e.all_day)
    image = clean_url(e.image_url)
    url = e.url[:1500]
    return Opportunity(
        kind="event",
        status="review",
        title=_text(e.title, 300) or "Untitled event",
        organizer=_text(e.organizer, 200),
        summary=_summary(e.description),
        event_date=day,
        event_time=time,
        location=_text(e.location, 200),
        region=clean_region(e.region),
        apply_url=clean_url(url),
        source_url=url,
        image_url=image,
        image_credit=image_credit_for(image) if image else None,
        found_via="search",
        ai_model=model,
    )


def from_listings(db: Session, known: set[str], today: date, http: httpx.Client, taken: set[tuple] | None = None) -> ListingsResult:
    """Read the event listings, screen new dated events with the AI and add the kept ones to the session
    (the caller commits). Already known links, and events already saved under another link (`taken`: keys
    from event_key, updated here), are skipped. Platform events outside the region are left out."""
    taken = taken if taken is not None else set()
    out = ListingsResult()
    events, pages, out.errors = read_listings(event_feeds(db), http)
    fresh: list[Listed] = []
    fresh_keys: set[tuple] = set()
    for e in sorted(events, key=lambda e: e.start):  # soonest first: those matter most
        key = _norm(e.url)
        if key in out.handled:
            continue
        out.handled.add(key)
        if key in known:
            out.known += 1
            continue
        if not e.local and (e.region or "").upper() not in REGION_CODES:
            continue  # an online or out-of-region event on Meetup or Eventbrite
        day = day_and_time(e.start, e.all_day)[0]
        if day < today:
            continue
        ekey = event_key(e.title, day)
        if ekey in taken or ekey in fresh_keys:
            out.known += 1  # the same event under another link
            continue
        fresh_keys.add(ekey)
        fresh.append(e)
    out.pages = [p for p in pages if _norm(p.url) not in out.handled]
    to_screen, later = fresh[:SCREEN_LIMIT], fresh[SCREEN_LIMIT:]
    out.waiting = len(later)
    if not to_screen:
        return out

    decisions, model, error = screen(db, to_screen)
    for n, e in enumerate(to_screen):
        if n not in decisions:
            out.handled.discard(_norm(e.url))  # undecided: try again next time
            out.waiting += 1
            continue
        out.screened += 1
        if decisions[n]:
            o = to_opportunity(e, model)
            taken.add(event_key(o.title, o.event_date))
            db.add(o)
            out.added.append(o)
        else:
            out.dropped.append(e.url)
    if error:
        out.errors.append("The AI couldn't screen some listed events; they'll be tried again next time.")
    return out
