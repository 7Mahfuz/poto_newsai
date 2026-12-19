"""Scoop Radar: public records that are early stories, before any press release.

- SEC Form D filings from companies based in the region (a startup reporting a funding round), read from EDGAR.
- New federal SBIR/STTR awards to small businesses in the region, read from USAspending.gov.

Each record becomes a Signal. It is matched against what NewsAI already knows (the Potomac24 organization list,
covered companies, earlier stories) so the editor sees "you covered them in March" at a glance. Writing a story
works like a Funding card: the record's facts become a fact sheet (no AI reading step, nothing guessed) and the
normal writer chain runs with the scoop writer's rules (raised vs. seeking, attribution to the filing).
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import AppSetting, GeneratedArticle, RawArticle, Signal, Source
from app.services.fetch import edgar, usaspending

log = logging.getLogger(__name__)

SETTINGS_KEY = "radar_settings"
LAST_CHECK_KEY = "radar_last_check"
REGION_STATES = ["MD", "VA", "DC", "PA"]
DEFAULTS = {"states": ["MD", "VA", "DC"], "awards": True, "first_days": 21}
MAX_NEW_DOCS = 80  # Form D documents read per check (each is one polite request to sec.gov)
MAX_SIGNALS_PER_STORY = 6
AUTO_CHECK_SECONDS = 3 * 3600
INTERNAL_SOURCE_URL = "internal://signals"
INTERNAL_SOURCE_NAME = "Public filings & awards"
STATE_NAMES = {"MD": "Maryland", "VA": "Virginia", "DC": "Washington, D.C.", "PA": "Pennsylvania"}

session_factory = SessionLocal  # tests point this at their own database
_check_lock = threading.Lock()


class RadarError(ValueError):
    """A message for the editor."""


# ---- settings ----------------------------------------------------------------------------------------------


def _get(db: Session, key: str):
    row = db.get(AppSetting, key)
    return row.value if row else None


def _put(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    db.commit()


def settings(db: Session) -> dict:
    saved = _get(db, SETTINGS_KEY) or {}
    out = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    out["states"] = [s for s in out["states"] if s in REGION_STATES] or DEFAULTS["states"]
    return out


def save_settings(db: Session, states: list[str], awards: bool) -> dict:
    states = [s for s in dict.fromkeys(s.upper() for s in states) if s in REGION_STATES]
    if not states:
        raise RadarError("Pick at least one state to watch.")
    _put(db, SETTINGS_KEY, {"states": states, "awards": bool(awards)})
    return settings(db)


def last_check(db: Session) -> dict | None:
    return _get(db, LAST_CHECK_KEY)


# ---- money and names ---------------------------------------------------------------------------------------


def money(v: float | None) -> str | None:
    if v is None:
        return None
    if v >= 1_000_000_000:
        return f"${v / 1_000_000_000:.1f}B".replace(".0B", "B")
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M".replace(".0M", "M")
    if v >= 1_000:
        return f"${round(v / 1_000):,}K"
    return f"${v:,.0f}"


_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|l l c|lp|l p|llp|ltd|limited|corp|corporation|co|company|plc|pbc|holdings|the)\b"
)


def name_key(name: str) -> str:
    """"Treseder AI, Inc." -> "treseder ai" (for matching the same company written differently)."""
    s = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    s = _SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _day(d: date | None) -> str | None:
    return f"{d:%B} {d.day}, {d.year}" if d else None


def _date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


# ---- what we already know ----------------------------------------------------------------------------------


def _org_index(db: Session) -> dict[str, dict]:
    from app.services import potomac24_list

    out = {}
    for o in potomac24_list.load(db).get("organizations") or []:
        key = name_key(o.get("name") or "")
        if len(key) >= 4:
            out[key] = {"kind": "org", "name": o["name"], "group": o.get("group") or "core", "url": (o.get("links") or {}).get("website") or o.get("coverage_url")}
    return out


def match(db: Session, company: str, orgs: dict[str, dict] | None = None) -> list[dict]:
    key = name_key(company)
    if len(key) < 4:
        return []
    orgs = _org_index(db) if orgs is None else orgs
    found: list[dict] = []
    if key in orgs:
        found.append(orgs[key])
    # Earlier stories that name the company (a whole-word match on its name without "Inc.").
    words = key.split()
    probe = " ".join(words[:3])
    rows = db.execute(
        select(GeneratedArticle.id, GeneratedArticle.headline, GeneratedArticle.status, GeneratedArticle.created_at)
        .where(or_(func.lower(GeneratedArticle.headline).contains(probe), func.lower(GeneratedArticle.body_md).contains(probe)))
        .order_by(GeneratedArticle.created_at.desc())
        .limit(3)
    ).all()
    for gid, headline, status, created in rows:
        found.append({"kind": "story", "name": headline, "id": gid, "status": status, "date": created.date().isoformat() if created else None})
    return found


# ---- turning records into signals --------------------------------------------------------------------------


def _form_d_title(company: str, d: dict, is_fund: bool, is_amendment: bool) -> str:
    sold, total = d.get("total_sold"), d.get("total_offering")
    sec = ", ".join(d.get("securities") or [])
    what = f" ({sec})" if sec and not is_fund else ""
    if is_fund:
        target = f" seeking {money(total)}" if total else ""
        return f"{company}: investment fund{target}" + (f", {money(sold)} raised so far" if sold else "")
    if sold and total and total > sold:
        line = f"{company} raised {money(sold)} of a {money(total)} round{what}"
    elif sold:
        line = f"{company} raised {money(sold)}{what}"
    elif total:
        line = f"{company} is raising {money(total)}{what}"
    else:
        line = f"{company} filed to raise money privately{what}"
    return ("Update: " if is_amendment else "") + line


# Form D industry groups for property deals: real news only rarely, so the list hides them unless asked.
REAL_ESTATE = {"Commercial", "Construction", "REITS and Finance", "Residential", "Other Real Estate"}


def sector(doc: dict) -> str:
    """fund | real_estate | company"""
    if doc.get("industry") == "Pooled Investment Fund" or "pooled investment fund interests" in (doc.get("securities") or []):
        return "fund"
    return "real_estate" if doc.get("industry") in REAL_ESTATE else "company"


def form_d_signal(hit: dict, doc: dict, orgs: dict[str, dict], db: Session) -> Signal:
    company = hit["company"]
    kind = sector(doc)
    is_fund = hit["is_fund"] or kind == "fund"
    city = doc.get("city") or hit.get("city")
    state = doc.get("state") or hit.get("state")
    amount = doc.get("total_sold") if doc.get("total_sold") else doc.get("total_offering")
    details = {**doc, "form": hit.get("form"), "items": hit.get("items"), "co_issuers": hit.get("co_issuers"), "cik": hit["cik"],
               "sector": "fund" if is_fund else kind}
    return Signal(
        kind="form_d",
        source_ref=hit["adsh"],
        company=company[:300],
        city=city,
        state=state,
        amount=amount,
        amount_text=money(amount),
        filed_on=_date(hit.get("filed_on")),
        title=_form_d_title(company, doc, is_fund, hit["is_amendment"])[:500],
        url=edgar.filing_url(hit["cik"], hit["adsh"]),
        is_fund=is_fund,
        is_amendment=hit["is_amendment"],
        details=details,
        matched=match(db, company, orgs) or None,
        status="new",
    )


def award_signal(a: dict, orgs: dict[str, dict], db: Session) -> Signal:
    phase = f" Phase {a['phase']}" if a.get("phase") else ""
    agency = a.get("sub_agency") or a.get("agency") or "a federal agency"
    amt = money(a.get("amount"))
    title = f"{a['company']} won {('a ' + amt) if amt else 'an'} {a['program']}{phase} award from {agency}"
    return Signal(
        kind="award",
        source_ref=f"award:{a['award_id']}"[:200],
        company=a["company"][:300],
        city=a.get("city"),
        state=a.get("state"),
        amount=a.get("amount"),
        amount_text=amt,
        filed_on=_date(a.get("start_date")),
        title=title[:500],
        url=a["url"],
        is_fund=False,
        is_amendment=False,
        details=a,
        matched=match(db, a["company"], orgs) or None,
        status="new",
    )


def check(db: Session, days: int | None = None, *, today: date | None = None) -> dict:
    """Look for new filings and awards. Safe to run any time: records already seen are skipped."""
    if not _check_lock.acquire(blocking=False):
        raise RadarError("A check is already running. It takes about a minute; the list updates when it's done.")
    try:
        return _check(db, days, today or date.today())
    finally:
        _check_lock.release()


def _check(db: Session, days: int | None, today: date) -> dict:
    conf = settings(db)
    last = last_check(db)
    if days is None:
        if last and last.get("at"):
            since = datetime.fromisoformat(last["at"]).date() - timedelta(days=2)  # filings appear with a delay
            days = max(3, min(30, (today - since).days))
        else:
            days = conf["first_days"]
    days = max(1, min(60, days))
    start = today - timedelta(days=days)
    orgs = _org_index(db)
    known = set(db.scalars(select(Signal.source_ref)))
    added: list[Signal] = []
    errors: list[str] = []
    found_d = found_awards = 0

    with edgar.client() as http:
        try:
            hits = edgar.search_form_d(http, conf["states"], start, today)
            found_d = len(hits)
            fresh = [h for h in hits if h["adsh"] not in known][:MAX_NEW_DOCS]
            for h in fresh:
                try:
                    doc = edgar.fetch_form_d(http, h["cik"], h["adsh"])
                except edgar.EdgarError as e:
                    errors.append(f"{h['company']}: {e}")
                    continue
                sig = form_d_signal(h, doc, orgs, db)
                db.add(sig)
                added.append(sig)
                known.add(h["adsh"])
        except edgar.EdgarError as e:
            errors.append(f"SEC filings: {e}")
        if conf["awards"]:
            try:
                awards = usaspending.sbir_awards(http, conf["states"], start, today)
                found_awards = len(awards)
                for a in awards:
                    ref = f"award:{a['award_id']}"[:200]
                    if ref in known:
                        continue
                    sig = award_signal(a, orgs, db)
                    db.add(sig)
                    added.append(sig)
                    known.add(ref)
            except usaspending.AwardsError as e:
                errors.append(f"Federal awards: {e}")
    db.commit()

    # Feed the Ecosystem Map with the people and companies in the new records (no AI needed).
    try:
        from app.services import ecosystem

        for sig in added:
            ecosystem.ingest_signal(db, sig)
        db.commit()
    except Exception as e:  # noqa: BLE001 - the map is a bonus; the radar result stands
        db.rollback()
        log.warning("Ecosystem map: could not add new signals (%s)", e)

    result = {
        "at": datetime.now(timezone.utc).isoformat(),
        "days": days,
        "states": conf["states"],
        "form_d_found": found_d,
        "awards_found": found_awards,
        "added": len(added),
        "added_companies": sum(1 for s in added if not s.is_fund),
        "matched": sum(1 for s in added if s.matched),
        "errors": errors[:8],
    }
    _put(db, LAST_CHECK_KEY, result)
    return result


def start_auto_check() -> None:
    """Check every few hours while the server is awake (a sleeping free server checks when it wakes)."""

    def loop() -> None:
        time.sleep(90)
        while True:
            try:
                from app.services.daily_desk import auto_news_enabled

                with session_factory() as db:
                    # "Automatic news" off: Scoop Radar is checked only when an editor presses Check now
                    out = check(db) if auto_news_enabled(db) else {"added": 0}
                if out["added"]:
                    log.info("Scoop Radar: %s new record(s)", out["added"])
            except Exception as e:  # noqa: BLE001 - try again next time
                log.warning("Scoop Radar check failed: %s", e)
            time.sleep(AUTO_CHECK_SECONDS)

    threading.Thread(target=loop, name="radar-auto-check", daemon=True).start()


# ---- a story from signals ----------------------------------------------------------------------------------


def _role_words(roles: list[str]) -> str:
    roles = [r.lower() for r in roles if r]
    return " and ".join(roles) if roles else "a related person"


def fact_lines(s: Signal) -> list[str]:
    d = s.details or {}
    where = ", ".join(x for x in (s.city, STATE_NAMES.get(s.state or "", s.state)) if x)
    if s.kind == "award":
        lines = [f"{s.company} is a small business" + (f" based in {where}." if where else ".")]
        phase = f" Phase {d['phase']}" if d.get("phase") else ""
        agency = d.get("sub_agency") or d.get("agency")
        line = f"According to federal spending records (USAspending.gov), {s.company} received a new {d.get('program', 'SBIR')}{phase} award"
        if agency:
            line += f" from {agency}" + (f" ({d['agency']})" if d.get("agency") and d.get("agency") != agency else "")
        if s.amount:
            line += f" worth {money(s.amount)} (${s.amount:,.0f})"
        lines.append(line + ".")
        if s.filed_on:
            lines.append(f"The award starts on {_day(s.filed_on)}.")
        if d.get("description"):
            lines.append(f"The award description reads: \"{d['description'][:600]}\"")
        lines.append("SBIR and STTR are federal programs that fund research and development at small U.S. businesses; Phase I tests feasibility, Phase II funds development, and Phase III moves the work toward commercial or government use.")
        lines.append(f"Award record: {s.url}")
    else:
        lines = [f"{s.company} filed a Form D with the U.S. Securities and Exchange Commission on {_day(s.filed_on) or 'a recent date'}" + (", amending an earlier filing." if s.is_amendment else ".")]
        lines.append("A Form D is a short notice companies file when they sell securities privately (without a public offering). It does not name investors.")
        if where:
            lines.append(f"The company lists its main office in {where}.")
        if d.get("year_incorporated"):
            lines.append(f"It was incorporated in {d['year_incorporated']}" + (f" in {d['jurisdiction']}" if d.get("jurisdiction") else "") + ".")
        if d.get("industry"):
            lines.append(f"Industry given in the filing: {d['industry']}.")
        if s.is_fund:
            lines.append("The filing is for a pooled investment fund" + (f" ({d['fund_type']})" if d.get("fund_type") else "") + ", not an operating company.")
        if d.get("securities"):
            lines.append(f"Securities offered: {', '.join(d['securities'])}.")
        if d.get("total_offering"):
            lines.append(f"Total offering amount: {money(d['total_offering'])} (${d['total_offering']:,.0f}).")
        elif d.get("total_offering_indefinite"):
            lines.append("The total offering amount is listed as indefinite.")
        if d.get("total_sold") is not None:
            lines.append(f"Amount already sold, according to the filing: {money(d['total_sold']) if d['total_sold'] else '$0'}" + (f" (${d['total_sold']:,.0f})." if d.get("total_sold") else "."))
        if d.get("total_remaining"):
            lines.append(f"Amount remaining to be sold: {money(d['total_remaining'])}.")
        if d.get("investors"):
            lines.append(f"Number of investors who have already invested: {d['investors']}.")
        if d.get("first_sale"):
            lines.append(f"Date of first sale: {_day(_date(d['first_sale']))}.")
        elif d.get("yet_to_occur"):
            lines.append("The first sale has not happened yet.")
        if d.get("minimum_investment"):
            lines.append(f"Minimum investment accepted: {money(d['minimum_investment'])}.")
        for p in (d.get("people") or [])[:6]:
            lines.append(f"The filing lists {p['name']} as {_role_words(p.get('roles') or [])}" + (f" ({p['note']})" if p.get("note") else "") + ".")
        if d.get("revenue_range") and d["revenue_range"] != "Decline to Disclose":
            lines.append(f"Revenue range disclosed: {d['revenue_range']}.")
        lines.append(f"Filing: {s.url}")
    for m in s.matched or []:
        if m.get("kind") == "story":
            lines.append(f"Potomac24 previously wrote about the company: \"{m['name']}\".")
        elif m.get("kind") == "org":
            lines.append(f"{m['name']} is on the Potomac24 list of {'covered companies' if m.get('group') == 'companies' else 'organizations'}.")
    return lines


def fact_sheet(s: Signal) -> dict:
    return {
        "headline_topic": s.title,
        "who": [s.company] + [p["name"] for p in ((s.details or {}).get("people") or [])[:4]],
        "where": ", ".join(x for x in (s.city, s.state) if x) or None,
        "when": _day(s.filed_on),
        "facts": fact_lines(s),
        "quotes": [],
        "category": "Business",
        "_model": "from the public record",
        "_prompt": "public record",
    }


def internal_source(db: Session) -> Source:
    src = db.scalar(select(Source).where(Source.url == INTERNAL_SOURCE_URL))
    if src is None:
        src = Source(name=INTERNAL_SOURCE_NAME, type="manual", url=INTERNAL_SOURCE_URL, active=False, category="Business")
        db.add(src)
        db.flush()
    return src


def load_signals(db: Session, ids: list[int]) -> list[Signal]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise RadarError("Pick at least one record.")
    if len(ids) > MAX_SIGNALS_PER_STORY:
        raise RadarError(f"A story can cover at most {MAX_SIGNALS_PER_STORY} records. Untick some and try again.")
    found = {s.id: s for s in db.scalars(select(Signal).where(Signal.id.in_(ids)))}
    if len(found) < len(ids):
        raise RadarError("Some of these records are gone. Refresh the page and pick again.")
    return [found[i] for i in ids]


def roundup_note(count: int, style_note: str | None) -> str | None:
    if count < 2:
        return style_note
    note = (
        f"This is a ROUNDUP of {count} public records (funding filings and/or federal awards): a short intro, then one "
        "section per company (## subhead with its name), largest amount first."
    )
    return f"{note} {style_note}" if style_note else note


def draft_from_signals(db: Session, ids: list[int], *, style_note: str | None = None) -> GeneratedArticle:
    from app.services.writer import generate_from_sources

    sigs = load_signals(db, ids)
    sigs.sort(key=lambda s: -(s.amount or 0))
    src = internal_source(db)
    batch = uuid.uuid4().hex[:12]
    sources = []
    for s in sigs:
        a = RawArticle(
            source_id=src.id, url=f"{INTERNAL_SOURCE_URL}/{s.id}/{batch}", title=s.title, author=s.company,
            text="\n".join(fact_lines(s)), status="manual", facts=fact_sheet(s),
        )
        a.source = src
        db.add(a)
        sources.append(a)
    db.flush()
    gen = generate_from_sources(db, sources, style_note=roundup_note(len(sigs), style_note), writer_prompt="scoop_writer")
    for s in sigs:
        s.status, s.article_id = "drafted", gen.id
    db.commit()
    return gen
