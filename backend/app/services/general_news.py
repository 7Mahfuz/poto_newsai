"""General News: business, startup and university news from DC, Maryland, Virginia and Pennsylvania, a second stream
beside Potomac24.

What it covers is the client's brief of 2026-12-30 (TOPICS below, prompt "general_check" in Settings): startups, funding,
universities, business leaders, campus and business events, technology, government and economic development. The sources
are in data/general_news_sources.json, each read with our own fetcher on 2026-12-11 or 2026-12-30:
- regional newspapers, TV and radio ("news"): they also carry crime, weather and sports, which the check leaves out,
- university newsrooms, business media and chambers, government, and funding organizations,
- news searches ("search") for universities and funders whose own sites refuse the app (Johns Hopkins, Georgetown, GWU,
  Penn, Pitt, VIPC ...). TEDCO, UMBC, Maryland Commerce and others on the Potomac24 list are read there, not here.

Nothing is read by itself (settings.general_auto): "Get news" reads the sources, keep_relevant() picks what fits the
brief, and drafts are written for the chosen days, the last 24 hours and the most important first; room left over goes
to important stories of the week before that have no draft yet. Drafts land in General News Review, by state.
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DeskItem, as_utc

log = logging.getLogger(__name__)

STREAM = "general"
P24 = "p24"
STREAMS = (P24, STREAM)
REGIONS = {"DC": "Washington, DC", "MD": "Maryland", "VA": "Virginia", "PA": "Pennsylvania"}
BUNDLED = Path(__file__).resolve().parent.parent / "data" / "general_news_sources.json"


@lru_cache(maxsize=1)
def outlets() -> list[dict]:
    """The bundled outlets: {"id", "name", "region", "url", "type", "feed", "group"}. Missing file = no outlets."""
    if not BUNDLED.exists():
        return []
    rows = json.loads(BUNDLED.read_text(encoding="utf-8"))
    return [r for r in rows if r.get("id") and r.get("name") and r.get("region") in REGIONS and r.get("feed")]


def organizations() -> list[dict]:
    """The outlets in the shape potomac24_scan.scan() reads (one news feed each)."""
    return [
        {
            "id": f"general-{o['id']}",
            "name": o["name"],
            "region": o["region"],
            "kind": o.get("group") or "news",
            "feeds": [{
                "id": f"general-{o['id']}-0",
                "label": "News",
                # A search lists other outlets' articles: the draft credits the outlet, not the search.
                "channel": "mentions" if o.get("group") == "search" else "news",
                "type": o.get("type") or "rss",
                # "website": the fetcher finds the feed from the homepage each time (the found feed is in "feed")
                "url": o["url"] if o.get("type") == "website" else o["feed"],
                "category": "General",
            }],
        }
        for o in outlets()
    ]


# Not stories: wire round-ups some outlets mix into their feeds ("AP Top News at 1:03 p.m. EST"); the wire pages
# are also blocked to us by the outlet's robots.txt (e.g. the Inquirer's /wires/).
_WIRE_URL = re.compile(r"/wires?/", re.I)
_WIRE_TITLE = re.compile(r"^AP (Top|Headlines|News)\b.*\bat \d{1,2}:\d{2}", re.I)


def is_story(item: dict) -> bool:
    return not (_WIRE_URL.search(item.get("url") or "") or _WIRE_TITLE.search(item.get("title") or ""))


def regions_by_org() -> dict[str, str]:
    return {org["id"]: org["region"] for org in organizations()}


def region_counts() -> dict[str, int]:
    out = {r: 0 for r in REGIONS}
    for o in outlets():
        out[o["region"]] += 1
    return out


# ---- Does it fit the client's brief? -----------------------------------------------------------------------
TOPICS = {
    "startups": "Startups & entrepreneurship",
    "funding": "Funding & investment",
    "university": "University innovation",
    "leaders": "Business leaders",
    "campus": "Campus news & events",
    "events": "Business events",
    "technology": "Technology & AI",
    "economy": "Government & economic development",
}
CHECK_KEY = "brief_check"  # DeskItem.extra: {"fit", "topic", "score", "why"}
CHECK_BATCH = 20
CHECK_WORKERS = 3  # batches asked at once (fewer when there are fewer free AI keys: one key refuses a second request)
MAX_CHECKS = 160  # items judged in one press, the likeliest and newest first; the rest wait for the next one
MAX_WEEK_CHECKS = 60  # of the week before, when there is room for more drafts
WEEK_SCORE = 4  # an older story is only picked up when it is this important (1-5)
KNOWN_TITLES = 40
DATED_PER_FEED, DATED_PER_SCAN = 3, 60

# Added to the writer's instructions for General News drafts.
ANGLE_NOTE = (
    "This is regional business news for founders, small businesses, investors, universities and officials in Washington, "
    "D.C., Maryland, Virginia and Pennsylvania. Lead with what is new for them, as far as the sources say it: the money, "
    "jobs, companies, research or deadline. Turn an announcement into a news story, never a promotion. Say plainly when "
    "something is planned, proposed or not confirmed, and keep the day it was announced apart from the day it takes place."
)

_BUSINESS = re.compile(
    r"\b(start-?ups?|entrepreneurs?\w*|founders?|co-founders?|business(?:es)?|compan(?:y|ies)|compan\w+ expan\w+|investors?|"
    r"invest(?:s|ed|ing|ments?)|venture|funding|funds?|grants?|seed round|series [a-e]|accelerators?|incubators?|"
    r"universit(?:y|ies)|college|campus|research(?:ers)?|patents?|technolog\w+|tech|AI|artificial intelligence|cyber\w*|"
    r"bio(?:tech|health|science)\w*|medtech|fintech|quantum|CEO|chief executive|chamber of commerce|econom(?:y|ic)|jobs|"
    r"manufactur\w+|headquarters|merger|acqui(?:res?|red|sition)|pitch|innovation|contract)\b", re.I)
_JUNK = re.compile(
    r"\b(shooting|shot|stabb\w+|homicide|murder\w*|manslaughter|killed|dies|dead|arrest(?:ed|s)?|carjack\w*|robber\w*|"
    r"burglar\w*|missing (?:girl|boy|man|woman|teen|child)|crash|house fire|obituary|forecast|snow|storm|weather|"
    r"ravens|commanders|steelers|eagles|orioles|nationals|capitals|wizards|phillies|penguins|flyers|76ers|touchdown|"
    r"quarterback|playoffs?|lottery|horoscope|recipe)\b", re.I)


REPEATS_SYSTEM = """You get numbered news headlines with their first lines. Find the ones that report the SAME news: the
same event, deal, decision or announcement, told by different outlets. Two stories about the same company, person or
topic but different news are not the same. When unsure, leave them apart.
Reply with JSON only: {"same": [[int, int, ...], ...]} (each list: the numbers that tell one story; [] when none do)."""


def topic_of(item: DeskItem) -> str | None:
    return ((item.extra or {}).get(CHECK_KEY) or {}).get("topic")


def score_of(item: DeskItem) -> int:
    return ((item.extra or {}).get(CHECK_KEY) or {}).get("score") or 0


def _mark(d: DeskItem, fit: bool, why: str, topic: str | None = None, score: int = 0) -> None:
    d.extra = {**(d.extra or {}), CHECK_KEY: {"fit": fit, "topic": topic, "score": score, "why": why}}
    if not fit and d.article_id is None:
        d.status = "skipped"
        d.error = f"Outside the General News brief{': ' + why if why else ''}. Press Write draft if it belongs."


def _known(db: Session, leave_out: set[int]) -> list[DeskItem]:
    """The week's stories that have a draft, from every list: a new item telling one of them is not written again."""
    since = datetime.now(timezone.utc) - timedelta(days=7)
    rows = db.scalars(select(DeskItem).where(DeskItem.found_at >= since, DeskItem.article_id.is_not(None))
                      .order_by(DeskItem.found_at.desc()).limit(KNOWN_TITLES + len(leave_out)))
    return [d for d in rows if d.id not in leave_out][:KNOWN_TITLES]


def _answer(db: Session, a: dict, part: list[DeskItem], known: list[DeskItem]) -> None:
    n = a.get("n")
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(part) or not isinstance(a.get("fit"), bool):
        return
    d, why = part[n - 1], str(a.get("why") or "").strip()[:200]
    region = str(a.get("region") or "").strip().upper()
    if not a["fit"]:
        return _mark(d, False, why)
    if region not in REGIONS:
        return _mark(d, False, why if region == "NONE" and why else "no clear link to DC, Maryland, Virginia or Pennsylvania")
    try:
        score = min(5, max(1, int(a.get("score") or 3)))
    except (TypeError, ValueError):
        score = 3
    topic = a.get("topic") if a.get("topic") in TOPICS else "startups"
    _mark(d, True, why, topic, score)
    d.region = region  # where the story is, not where the outlet is
    same = str(a.get("same_as") or "").strip().upper()
    twin = None
    if same.startswith("K") and same[1:].isdigit() and 1 <= int(same[1:]) <= len(known):
        twin = known[int(same[1:]) - 1]
    elif same.isdigit() and 1 <= int(same) < n:  # only an earlier one: two items can't point at each other
        twin = part[int(same) - 1]
        if twin.status == "duplicate":
            twin = db.get(DeskItem, (twin.extra or {}).get("merged_into") or 0)
        elif not ((twin.extra or {}).get(CHECK_KEY) or {}).get("fit"):
            twin = None
    if twin is not None and twin.id != d.id and d.article_id is None:
        d.status, d.error = "duplicate", f"Same story as “{twin.title[:200]}” ({twin.org_name})."
        d.extra = {**d.extra, "merged_into": twin.id}


def _workers() -> int:
    from app.services.llm.router import get_router

    providers = getattr(get_router(), "providers", {}).values()
    keys = sum(len(p.pool) for p in providers if getattr(p, "pool", None) is not None and p.available())
    return max(1, min(CHECK_WORKERS, keys))


def keep_relevant(db: Session, items: list[DeskItem], limit: int = MAX_CHECKS) -> list[DeskItem]:
    """The items that fit the client's brief. The others are marked "skipped" with the reason (an editor can still
    press Write draft); a story already told by another item becomes its duplicate. Each item is judged once. When no
    AI answers, only headlines with business, startup or university words are kept, and the rest is judged next time."""
    from app.services.llm.router import LLMError, get_router
    from app.services.prompts_store import get_active

    def checked(d: DeskItem) -> dict | None:
        return (d.extra or {}).get(CHECK_KEY)

    def likely(d: DeskItem) -> bool:
        """From a university, funder or business source, or in business words: judged before a TV station's other news."""
        return kinds.get(d.org_id, "") != "news" or bool(_BUSINESS.search(f"{d.title} {d.summary or ''}"))

    kinds = {o["id"]: o["kind"] for o in organizations()}
    for d in items:
        if not checked(d) and _JUNK.search(d.title) and not _BUSINESS.search(f"{d.title} {d.summary or ''}"):
            _mark(d, False, "crime, weather or sports")
    db.commit()
    todo = sorted((d for d in items if not checked(d)), key=lambda d: not likely(d))[:limit]
    system = get_active(db, "general_check").system if todo else ""
    known = _known(db, {d.id for d in todo}) if todo else []
    parts = [todo[at : at + CHECK_BATCH] for at in range(0, len(todo), CHECK_BATCH)]

    def question(part: list[DeskItem]) -> str:
        user = "ALREADY WRITTEN:\n" + ("\n".join(f"K{k}. {d.title[:160]}" for k, d in enumerate(known, 1)) or "(nothing)")
        user += "\n\nITEMS:\n" + "\n".join(
            f"{k}. [{d.org_name}, {d.region or '?'}] {d.title[:200]}. {' '.join((d.summary or '').split())[:280]}" for k, d in enumerate(part, 1))
        return user

    def ask(user: str) -> dict:
        try:
            return get_router().complete_json("general_check", system, user)[0]
        except LLMError as e:
            log.info("General News check unavailable: %s", e)
            return {}

    questions = [question(p) for p in parts]
    db.commit()  # the AI takes a while: don't hold the database meanwhile
    with ThreadPoolExecutor(max_workers=_workers()) as pool:
        # copy_context: "no paid Claude in automatic runs" (claude.free_ai_only) must hold in these threads too
        jobs = [pool.submit(copy_context().run, ask, q) for q in questions]
        found = [j.result() for j in jobs]
    for part, data in zip(parts, found):
        answers = data.get("items") if isinstance(data, dict) else None
        for a in answers if isinstance(answers, list) else []:
            if isinstance(a, dict):
                _answer(db, a, part, known)
        db.commit()

    def keep(d: DeskItem) -> bool:
        if d.status == "duplicate":
            return False
        c = checked(d)
        if c:
            return bool(c["fit"])
        return no_ai and bool(_BUSINESS.search(f"{d.title} {d.summary or ''}"))  # else: judged next time

    no_ai = bool(todo) and not any(found)
    kept = [d for d in items if keep(d)]
    return _merge_repeats(db, kept) if len(parts) > 1 else kept


def _merge_repeats(db: Session, kept: list[DeskItem]) -> list[DeskItem]:
    """The batches are judged apart, so one story can be kept in two of them: one last question over what was kept.
    The most important item stays (one that has a draft before all others)."""
    from app.services.llm.router import LLMError, get_router

    if len(kept) < 2:
        return kept
    user = "\n".join(f"{n}. {d.title[:200]}. {' '.join((d.summary or '').split())[:160]}" for n, d in enumerate(kept, 1))
    db.commit()
    try:
        data, _ = get_router().complete_json("general_check", REPEATS_SYSTEM, user)
    except LLMError as e:
        log.info("General News repeats not checked: %s", e)
        return kept
    for group in data.get("same") if isinstance(data.get("same"), list) else []:
        nums = [n for n in group if isinstance(n, int) and 1 <= n <= len(kept)] if isinstance(group, list) else []
        rows = [d for d in (kept[n - 1] for n in dict.fromkeys(nums)) if d.status != "duplicate"]
        if len(rows) < 2:
            continue
        first = min(rows, key=lambda d: (d.article_id is None, -score_of(d)))
        for d in rows:
            if d is not first and d.article_id is None:
                d.status, d.error = "duplicate", f"Same story as “{first.title[:200]}” ({first.org_name})."
                d.extra = {**(d.extra or {}), "merged_into": first.id}
    db.commit()
    return [d for d in kept if d.status != "duplicate"]


def ranked(items: list[DeskItem], now: datetime | None = None) -> list[DeskItem]:
    """The last 24 hours first, then by importance, then the newest (the client's order)."""
    day_ago = (now or datetime.now(timezone.utc)) - timedelta(hours=24)
    oldest = datetime.min.replace(tzinfo=timezone.utc)

    def key(d: DeskItem):
        when = as_utc(d.published_at) if d.published_at else oldest
        return (when < day_ago, -score_of(d), -when.timestamp() if d.published_at else 0)

    return sorted(items, key=key)


def choose(db: Session, items: list[DeskItem], start: datetime, end: datetime, cap: int, org_ids: set[str] | None = None) -> tuple[list[DeskItem], dict]:
    """What Get news writes: (stories in order, counts). `items`: the chosen days' news without a draft. When the days
    reach today and there is room under `cap`, important stories of the seven days before that nobody wrote are added."""
    fits = ranked(keep_relevant(db, items))
    stats = {"off_topic": sum(1 for d in items if d.status == "skipped"), "repeats": sum(1 for d in items if d.status == "duplicate")}
    now = datetime.now(timezone.utc)
    if len(fits) < cap and end > now:
        week = [d for d in db.scalars(
                    select(DeskItem).where(DeskItem.stream == STREAM, DeskItem.article_id.is_(None), DeskItem.status.in_(("queued", "older")),
                                           DeskItem.published_at >= start - timedelta(days=7), DeskItem.published_at < start)
                    .order_by(DeskItem.published_at.desc()))
                if org_ids is None or d.org_id in org_ids]
        older = [d for d in ranked(keep_relevant(db, week, MAX_WEEK_CHECKS)) if score_of(d) >= WEEK_SCORE][: cap - len(fits)]
        fits += older
        stats["from_week"] = len(older)
    return fits, stats


def step_write(db: Session, run_errors: list, limit: int) -> dict:
    """The hourly run's General News drafts (settings.general_auto): check the waiting items, then write a few."""
    from app.services import daily_desk

    waiting = list(db.scalars(select(DeskItem).where(DeskItem.stream == STREAM, DeskItem.status == "queued").order_by(DeskItem.published_at.desc()).limit(MAX_CHECKS)))
    fits = {d.id for d in keep_relevant(db, waiting)}
    for d in waiting:
        if d.id not in fits and d.status == "queued":
            d.status = "older"  # not judged (no AI answered) and no business words: listed, not written
    db.commit()
    return daily_desk.step_write(db, run_errors, limit, stream=STREAM)
