"""Regional brief: General News as the report the client asked for on 2026-12-30.

A. Top regional business & startup news   B. University startup & innovation news   C. Business leaders & startup profiles
D. Upcoming business & university events  E. Funding & business opportunities        F. News leads for journalists

A-C are the General News items that fit the brief (general_news.keep_relevant): the last 24 hours first, then the most
important of the chosen days. A story from before that, shown in a brief on an earlier day, is left out. Each is
summarized from its own page. D and E are the open entries of the Events, Funding and Pitch competitions pages, copied
as they are (an unknown field stays empty). F is suggested by the AI from A-C.

Checks that don't rely on the AI: a figure in a summary that its source doesn't contain is listed under "check", and a
person the source doesn't name is dropped. An editor starts it; it writes no drafts.
"""

from __future__ import annotations

import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import AppSetting, DeskItem, GeneratedArticle, Opportunity, RawArticle, as_utc
from app.services import general_news
from app.services.prompts_store import get_active

log = logging.getLogger(__name__)

KEY = "general_brief"
STUCK = timedelta(minutes=25)
MAX_DAYS = 14
MAX_STORIES = 24
BATCH = 3
TEXT_CHARS = 3500
SHORT_TEXT = 400  # less than this: the page couldn't be read, only the feed's lines
EVENT_DAYS = 60
MAX_LISTED = 25
COVERED_DAYS = 30
SECTIONS = {
    "top": "A. Top Regional Business & Startup News",
    "university": "B. University Startup & Innovation News",
    "leaders": "C. Business Leaders & Startup Profiles",
    "events": "D. Upcoming Business & University Events",
    "opportunities": "E. Funding & Business Opportunities",
    "leads": "F. News Leads for Journalists",
}
_SECTION_OF = {"university": "university", "campus": "university", "leaders": "leaders"}
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


class BriefBusy(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def state(db: Session) -> dict | None:
    row = db.get(AppSetting, KEY)
    return row.value if row is not None and isinstance(row.value, dict) else None


def _set(db: Session, value: dict) -> dict:
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value
    db.commit()
    return value


def running(db: Session) -> bool:
    cur = state(db)
    return bool(cur and cur.get("status") == "running" and _now() - datetime.fromisoformat(cur["started_at"]) < STUCK)


def begin(db: Session, date_from: date, date_to: date) -> dict:
    """Mark a brief as being prepared. The last finished one stays readable meanwhile."""
    from app.services import daily_desk

    if running(db):
        raise BriefBusy("A brief is already being prepared. It shows here when it's ready.")
    cur = daily_desk.refresh_state(db, general_news.STREAM)
    if cur and cur.get("status") == "running" and _now() - datetime.fromisoformat(cur["started_at"]) < daily_desk.REFRESH_STUCK:
        raise BriefBusy("Get news is reading the same sources right now. Try again when it has finished.")
    old = state(db) or {}
    return _set(db, {"status": "running", "step": "scan", "error": None, "started_at": _now().isoformat(), "finished_at": None,
                     "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
                     "covered": old.get("covered") or {}, "brief": old.get("brief")})


# ---- A, B, C ------------------------------------------------------------------------------------------------
def pick(db: Session, start: datetime, end: datetime, covered: dict, today: str) -> tuple[list[DeskItem], dict]:
    rows = list(db.scalars(
        select(DeskItem).where(DeskItem.stream == general_news.STREAM, DeskItem.status.notin_(("dismissed", "duplicate")),
                               DeskItem.published_at >= start, DeskItem.published_at < end)
        .order_by(DeskItem.published_at.desc())))
    fits = general_news.ranked(general_news.keep_relevant(db, rows))
    day_ago = _now() - timedelta(hours=24)
    fresh = [d for d in fits if as_utc(d.published_at) >= day_ago or covered.get(str(d.id), today) >= today]
    return fresh[:MAX_STORIES], {"found": len(rows), "fit": len(fits), "in_earlier_briefs": len(fits) - len(fresh),
                                 "more": max(0, len(fresh) - MAX_STORIES)}


def _read(url: str) -> str | None:
    from app.services.extract import fetch_and_extract
    from app.services.fetch.http import client

    try:
        with client() as http:
            page = fetch_and_extract(url, http)
    except Exception:  # noqa: BLE001 - the feed's lines are used instead
        return None
    return page.text if page else None


def texts(db: Session, items: list[DeskItem]) -> dict[int, str]:
    """Each story's own text: the page NewsAI kept when it wrote a draft, else the page read now, else the feed's lines."""
    kept = {r.url: r.text for r in db.scalars(select(RawArticle).where(RawArticle.url.in_([d.url for d in items]))) if r.text}
    todo = [d.url for d in items if d.url not in kept]
    db.commit()  # reading takes a while: don't hold the database meanwhile
    with ThreadPoolExecutor(max_workers=6) as pool:
        kept |= {u: t for u, t in zip(todo, pool.map(_read, todo)) if t}
    return {d.id: (kept.get(d.url) or d.summary or "").strip() for d in items}


def unsupported_numbers(answer: str, source: str) -> list[str]:
    """Figures in the AI's text that the source doesn't contain."""
    have = {n.replace(",", "") for n in _NUMBER.findall(source)}
    return list(dict.fromkeys(n for n in _NUMBER.findall(answer) if n.replace(",", "") not in have))


def _story(d: DeskItem, draft: GeneratedArticle | None) -> dict:
    from urllib.parse import urlparse

    host = (urlparse(d.url).hostname or "").removeprefix("www.")
    return {
        "id": d.id, "headline": d.title, "url": d.url, "source": host if d.channel == "mentions" else d.org_name,
        "published_at": as_utc(d.published_at).isoformat(), "region": d.region, "location": general_news.REGIONS.get(d.region or ""),
        "topic": general_news.TOPICS.get(general_news.topic_of(d) or "", "Business"), "score": general_news.score_of(d),
        "section": _SECTION_OF.get(general_news.topic_of(d) or "", "top"), "summary": d.summary, "why": None, "people": [],
        "confirmed": None, "check": [], "short_source": False, "ai": False,
        "article_id": draft.id if draft else None,
    }


def summarize(db: Session, items: list[DeskItem], text: dict[int, str]) -> tuple[list[dict], int]:
    """(the stories, how many the AI couldn't summarize: those keep the feed's own lines and say so)."""
    from app.services.llm.router import LLMError, get_router

    ids = [d.article_id for d in items if d.article_id]
    drafts = {a.id: a for a in db.scalars(select(GeneratedArticle).where(GeneratedArticle.id.in_(ids)))} if ids else {}
    out = [_story(d, drafts.get(d.article_id)) for d in items]
    system = get_active(db, "general_brief").system
    db.commit()
    for at in range(0, len(items), BATCH):
        part = out[at : at + BATCH]
        user = "\n\n".join(
            f"STORY {n}\nHEADLINE: {s['headline']}\nSOURCE: {s['source']}\nPUBLISHED: {s['published_at'][:10]}\nSTATE: {s['region']}\n"
            f"TEXT: {text.get(s['id'], '')[:TEXT_CHARS] or '(only the headline)'}" for n, s in enumerate(part, 1))
        try:
            data, _ = get_router().complete_json("general_brief", system, user)
        except LLMError as e:
            log.info("Regional brief: stories %d-%d not summarized (%s)", at + 1, at + len(part), e)
            continue
        answers = data.get("stories")
        for a in answers if isinstance(answers, list) else []:
            n = a.get("n") if isinstance(a, dict) else None
            if not isinstance(n, int) or not 1 <= n <= len(part) or not str(a.get("summary") or "").strip():
                continue
            s = part[n - 1]
            source = f"{s['headline']} {text.get(s['id'], '')}"
            s["summary"], s["why"] = str(a["summary"]).strip()[:1500], str(a.get("why") or "").strip()[:600] or None
            s["location"] = str(a.get("location") or "").strip()[:120] or s["location"]
            low = source.lower()
            people = a.get("people") if isinstance(a.get("people"), list) else []
            s["people"] = [{"name": str(p["name"])[:120], "role": str(p.get("role") or "")[:200]} for p in people
                           if isinstance(p, dict) and p.get("name") and str(p["name"]).lower() in low][:5]
            s["confirmed"] = a.get("confirmed") if isinstance(a.get("confirmed"), bool) else None
            s["check"] = unsupported_numbers(f"{s['summary']} {s['why'] or ''}", f"{source} {s['published_at'][:10].replace('-', ' ')}")
            s["ai"] = True
    for s in out:
        s["short_source"] = len(text.get(s["id"], "")) < SHORT_TEXT
    return out, sum(1 for s in out if not s["ai"])


# ---- D, E ---------------------------------------------------------------------------------------------------
def _in_region(o: Opportunity) -> bool:
    return bool(o.region) and ("National" in o.region or any(c.strip() in general_news.REGIONS for c in o.region.split(",")))


def listed(db: Session, today: date) -> tuple[list[dict], list[dict]]:
    """(upcoming events, open funding and competitions): the entries nobody hid, soonest first."""
    from app.services.opportunities import is_closed

    def row(o: Opportunity) -> dict:
        return {"id": o.id, "kind": o.kind, "title": o.title, "organizer": o.organizer, "description": o.summary, "eligibility": o.eligibility,
                "amount": o.amount, "date": o.event_date.isoformat() if o.event_date else None, "time": o.event_time, "venue": o.location,
                "deadline": o.deadline.isoformat() if o.deadline else None, "url": o.apply_url or o.source_url, "source_url": o.source_url,
                "region": o.region, "approved": o.status == "approved"}

    rows = [o for o in db.scalars(select(Opportunity).where(Opportunity.status != "hidden", or_(
                Opportunity.event_date >= today, Opportunity.deadline >= today, Opportunity.kind != "event")))
            if _in_region(o) and not is_closed(o, today)]
    last = today + timedelta(days=EVENT_DAYS)
    events = sorted((o for o in rows if o.kind == "event" and o.event_date and o.event_date <= last), key=lambda o: o.event_date)
    money = sorted((o for o in rows if o.kind != "event"), key=lambda o: o.deadline or o.event_date or date.max)
    return [row(o) for o in events[:MAX_LISTED]], [row(o) for o in money[:MAX_LISTED]]


# ---- F ------------------------------------------------------------------------------------------------------
def leads(db: Session, stories: list[dict]) -> list[dict]:
    from app.services.llm.router import LLMError, get_router

    if not stories:
        return []
    system = get_active(db, "general_leads").system
    db.commit()
    user = "\n\n".join(
        f"{n}. {s['headline']} ({s['location']})\n{s['summary'] or ''}\nPeople: {', '.join(p['name'] + ' (' + p['role'] + ')' for p in s['people']) or '-'}"
        for n, s in enumerate(stories, 1))
    try:
        data, _ = get_router().complete_json("general_brief", system, user)
    except LLMError as e:
        log.info("Regional brief: no leads (%s)", e)
        return []
    strings = lambda v, n: [str(x).strip()[:300] for x in v if str(x).strip()][:n] if isinstance(v, list) else []  # noqa: E731
    out = []
    for a in data.get("leads") if isinstance(data.get("leads"), list) else []:
        if not isinstance(a, dict) or not str(a.get("angle") or "").strip():
            continue
        nums = [n for n in a.get("stories") or [] if isinstance(n, int) and 1 <= n <= len(stories)] if isinstance(a.get("stories"), list) else []
        if not nums:
            continue  # an idea that rests on none of the stories has nothing to check it against
        out.append({"angle": str(a["angle"]).strip()[:400], "why": str(a.get("why") or "").strip()[:400] or None,
                    "interviews": strings(a.get("interviews"), 5), "questions": strings(a.get("questions"), 5),
                    "stories": [stories[n - 1]["id"] for n in dict.fromkeys(nums)]})
    return out[:6]


# ---- the run ------------------------------------------------------------------------------------------------
def run(db: Session) -> dict:
    """Read the sources, pick, summarize, list and suggest. begin() was called before."""
    from app.services import daily_desk

    cur = state(db) or {}
    try:
        date_from, date_to = date.fromisoformat(cur["date_from"]), date.fromisoformat(cur["date_to"])
        errors: list = []
        scan = daily_desk.step_scan_general(db, errors)
        cur = _set(db, {**cur, "step": "check"})
        today = daily_desk.eastern_day(_now())
        covered = cur.get("covered") or {}
        items, stats = pick(db, daily_desk.day_bounds(date_from)[0], daily_desk.day_bounds(date_to)[1], covered, today.isoformat())
        cur = _set(db, {**cur, "step": "read"})
        text = texts(db, items)
        cur = _set(db, {**cur, "step": "write"})
        stories, failed = summarize(db, items, text)
        events, money = listed(db, today)
        ideas = leads(db, stories)
        sections = {k: [s for s in stories if s["section"] == k] for k in ("top", "university", "leaders")}
        brief = {
            "date_from": cur["date_from"], "date_to": cur["date_to"], "created_at": _now().isoformat(),
            "sections": {**sections, "events": events, "opportunities": money, "leads": ideas},
            "stats": {**stats, "sources": scan.get("orgs", 0), "unread_sources": len(errors), "not_summarized": failed},
        }
        cutoff = (today - timedelta(days=COVERED_DAYS)).isoformat()
        covered = {k: v for k, v in covered.items() if v >= cutoff}
        for s in stories:
            covered.setdefault(str(s["id"]), today.isoformat())
        return _set(db, {**cur, "status": "done", "step": None, "finished_at": _now().isoformat(), "covered": covered, "brief": brief})
    except Exception as e:  # noqa: BLE001 - shown on the page
        log.exception("Regional brief failed")
        db.rollback()
        return _set(db, {**cur, "status": "failed", "step": None, "finished_at": _now().isoformat(), "error": daily_desk.friendly_error(e)})


# ---- Word document ------------------------------------------------------------------------------------------
def _day(iso: str | None) -> str:
    if not iso:
        return "Not stated"
    from app.services.daily_desk import eastern_day

    d = eastern_day(datetime.fromisoformat(iso)) if "T" in iso else date.fromisoformat(iso)
    return f"{d:%B} {d.day}, {d.year}"


def docx(brief: dict) -> bytes:
    from docx import Document
    from docx.shared import Pt

    from app.services.magazine import safe_text

    doc = Document()
    doc.styles["Normal"].font.name, doc.styles["Normal"].font.size = "Calibri", Pt(11)
    doc.add_heading("Potomac24 Regional Brief", 0)
    doc.add_paragraph(f"Maryland, Virginia, Washington, D.C. and Pennsylvania. News from {_day(brief['date_from'])} to {_day(brief['date_to'])}. "
                      f"Prepared {_day(brief['created_at'])} with AI: check each story against its source before publishing.")

    def line(label: str, value) -> None:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.add_run(f"{label}: ").bold = True
        p.add_run(safe_text(str(value or "Not stated")))

    s = brief["sections"]
    names = {x["id"]: x["headline"] for k in ("top", "university", "leaders") for x in s[k]}
    for key, title in SECTIONS.items():
        doc.add_heading(title, 1)
        if not s[key]:
            doc.add_paragraph("Nothing found for these days.")
        for x in s[key]:
            doc.add_heading(safe_text(x.get("headline") or x.get("title") or x.get("angle")), 2)
            if key in ("top", "university", "leaders"):
                line("Published", _day(x["published_at"]))
                line("Location", x["location"])
                line("Category", x["topic"])
                doc.add_paragraph(safe_text(x["summary"] or "Not summarized: read the source."))
                if x["why"]:
                    line("Why it matters", x["why"])
                if x["people"]:
                    line("People", "; ".join(f"{p['name']}, {p['role']}" if p["role"] else p["name"] for p in x["people"]))
                if x["confirmed"] is False:
                    line("Status", "Not confirmed")
                if x["check"]:
                    line("Check these figures (not found in the source)", ", ".join(x["check"]))
                line("Source", f"{x['source']}, {x['url']}")
            elif key == "events":
                line("Date and time", _day(x["date"]) + (f", {x['time']}" if x["time"] else ""))
                line("Venue", x["venue"])
                line("Organizer", x["organizer"])
                line("Description", x["description"])
                line("Registration", x["url"])
                line("Registration deadline", _day(x["deadline"]))
            elif key == "opportunities":
                line("Offered by", x["organizer"])
                line("Amount", x["amount"])
                line("Who can apply", x["eligibility"])
                line("Deadline", _day(x["deadline"]))
                line("Description", x["description"])
                line("Apply", x["url"])
            else:
                if x["why"]:
                    line("Why look into it", x["why"])
                line("Possible interviews", "; ".join(x["interviews"]))
                for q in x["questions"]:
                    doc.add_paragraph(safe_text(q), style="List Bullet")
                line("Based on", "; ".join(names[i] for i in x["stories"] if i in names))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
