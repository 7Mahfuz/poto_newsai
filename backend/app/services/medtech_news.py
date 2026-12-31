"""News from the Maryland MedTech list: a third stream beside Potomac24 and General News.

It reads the links kept on the Maryland MedTech page: each organization's news page and feed (free), and the LinkedIn
and Facebook pages of the organizations and the people (Apify, through social_posts). Items land on the MedTech desk
and drafts in MedTech News Review, written exactly like Potomac24's.

Not read: links an editor still has to check or removed; pages of a website that belongs to another organization
(Harpoon Medical's link opens Edwards), unless an editor added them; and whatever the Potomac24 list reads already
(TEDCO, Maryland Tech Council ...), so no story is written twice.

People and universities post greetings and team photos too, so an AI reader picks what is news before anything is
written (keep_news). An editor can still press Write draft on the rest.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, DeskItem, MedtechLink, MedtechOrg, MedtechPerson

log = logging.getLogger(__name__)

STREAM = "medtech"
SCANNED_KEY = "medtech_news_scanned_at"
DATED_PER_FEED = 5  # a news page without dates: its newest links are opened to read theirs
DATED_PER_SCAN = 40
CHECK_BATCH = 12
# A lab's list of journal papers (Frederick National Laboratory's feed): the record is new, the paper is often months old.
PAPER_RECORD = re.compile(r"Digital Object Identifier|Publication ID \d|PubMed ID", re.I)


def _place(url: str | None) -> tuple[str, str]:
    p = urlparse(url or "")
    return p.netloc.lower().removeprefix("www."), p.path.strip("/").lower()


def _on_p24(db: Session) -> tuple[set[str], set[tuple[str, str]]]:
    """LinkedIn names and websites the Potomac24 list reads."""
    from app.services import potomac24_list as p24
    from app.services.social_posts import _li_slug

    links = [o.get("links") or {} for o in p24.load(db).get("organizations") or [] if (o.get("group") or "core") == "core"]
    return {s for x in links if (s := _li_slug(x.get("linkedin") or ""))}, {_place(x["website"]) for x in links if x.get("website")}


def organizations(db: Session) -> list[dict]:
    """The people and organizations to read, in the shape potomac24_scan.scan() and social_posts.pages() use."""
    from app.services.social_posts import _li_slug

    slugs, sites = _on_p24(db)
    links: dict[tuple[str, int], list[MedtechLink]] = {}
    for x in db.scalars(select(MedtechLink).where(MedtechLink.status == "ok").order_by(MedtechLink.id)):
        links.setdefault(("person", x.person_id) if x.person_id else ("org", x.org_id), []).append(x)
    sections: dict[int, list[str]] = {}
    people = list(db.scalars(select(MedtechPerson).where(MedtechPerson.hidden.is_(False)).order_by(MedtechPerson.position, MedtechPerson.id)))
    for p in people:
        if p.org_id and p.section not in sections.setdefault(p.org_id, []):
            sections[p.org_id].append(p.section)

    def entry(kind: str, row, secs: list[str], mine: list[MedtechLink], website: str | None, logo: str | None) -> dict | None:
        oid = f"medtech-{kind}-{row.id}"
        if _place(website) in sites or any(_li_slug(x.url) in slugs for x in mine if x.platform == "linkedin"):
            return None
        first = lambda platform: next((x.url for x in mine if x.platform == platform), None)  # noqa: E731
        feeds = [{"id": f"{oid}-{n}", "label": "News feed" if x.platform == "feed" else "News page", "channel": "news",
                  "type": "rss" if x.platform == "feed" else "website", "url": x.url, "category": "Health"}
                 for n, x in enumerate(x for x in mine if x.platform in ("feed", "news"))]
        found = {"website": website, "linkedin": first("linkedin"), "facebook": first("facebook")}
        return {"id": oid, "name": row.name, "kind": kind, "sections": secs, "logo": logo, "feeds": feeds,
                "links": {k: v for k, v in found.items() if v}}

    out = []
    for o in db.scalars(select(MedtechOrg).where(MedtechOrg.hidden.is_(False)).order_by(MedtechOrg.id)):
        mine = [x for x in links.get(("org", o.id), []) if not o.site_is_other or x.found_on == "editor"]
        out.append(entry("org", o, sections.get(o.id, []), mine, None if o.site_is_other else o.website, o.logo_url))
    for p in people:
        out.append(entry("person", p, [p.section], links.get(("person", p.id), []), None, f"/api/uploads/{p.photo_id}" if p.photo_id else None))
    return [e for e in out if e]


def readable(o: dict) -> bool:
    return bool(o["feeds"] or o["links"].get("linkedin") or o["links"].get("facebook"))


def find(db: Session, org_id: str | None) -> dict | None:
    if not (org_id or "").startswith("medtech-"):
        return None
    return next((o for o in organizations(db) if o["id"] == org_id), None)


def pages(db: Session, org_ids=None) -> dict[str, list[dict]]:
    """The LinkedIn and Facebook pages to read. Two rows can share a page (a school and its office): read once."""
    out: dict[str, list[dict]] = {"linkedin": [], "facebook": []}
    seen: set[str] = set()
    for o in organizations(db):
        if org_ids is not None and o["id"] not in org_ids:
            continue
        for platform, rows in out.items():
            url = o["links"].get(platform)
            if url and url.lower().rstrip("/") not in seen and not (platform == "linkedin" and "/groups/" in url):
                seen.add(url.lower().rstrip("/"))
                rows.append({"url": url, "org_id": o["id"], "org_name": o["name"]})
    return out


def summary(db: Session) -> dict:
    """The dashboard's Maryland MedTech numbers: people, organizations and pages per section of the directory, and the
    drafts in review that came from them."""
    from app.models import GeneratedArticle
    from app.services import medtech

    drafts = dict(db.execute(
        select(DeskItem.org_id, func.count(func.distinct(GeneratedArticle.id)))
        .join(GeneratedArticle, GeneratedArticle.id == DeskItem.article_id)
        .where(GeneratedArticle.stream == STREAM, GeneratedArticle.status == "draft", DeskItem.org_id.is_not(None))
        .group_by(DeskItem.org_id)
    ).all())
    people = db.execute(select(MedtechPerson.section, MedtechPerson.org_id, MedtechPerson.id).where(MedtechPerson.hidden.is_(False))).all()
    shown = set(db.scalars(select(MedtechOrg.id).where(MedtechOrg.hidden.is_(False))))
    alive = {f"medtech-org-{i}" for i in shown} | {f"medtech-person-{pid}" for _, _, pid in people}
    links = db.execute(select(MedtechLink.status, MedtechLink.person_id, MedtechLink.org_id).where(MedtechLink.status != "removed")).all()
    links = [st for st, pid, oid in links if (f"medtech-person-{pid}" if pid else f"medtech-org-{oid}") in alive]
    sections = []
    for sec in medtech.sections(db):
        mine = [(oid, pid) for key, oid, pid in people if key == sec["key"]]
        orgs = {oid for oid, _ in mine if oid in shown}
        ids = [i for i in [*(f"medtech-org-{o}" for o in sorted(orgs)), *(f"medtech-person-{pid}" for _, pid in mine)] if drafts.get(i)]
        sections.append({"key": sec["key"], "title": sec["title"], "note": sec.get("note"), "people": len(mine), "orgs": len(orgs),
                         "drafts": sum(drafts[i] for i in ids), "draft_org_ids": ids})
    return {"people": len(people), "orgs": len(shown), "links": links.count("ok"), "to_check": links.count("check"), "sections": sections}


def _p24_twins(db: Session) -> dict[str, list[str]]:
    """"medtech-org-5" -> ids on the Potomac24 list. Those rows are read by that list (see organizations), so their
    news carries its ids."""
    from app.services import potomac24_list as p24
    from app.services.social_posts import _li_slug

    slugs: dict[str, list[str]] = {}
    sites: dict[tuple[str, str], list[str]] = {}
    for o in p24.load(db).get("organizations") or []:
        links = o.get("links") or {}
        if (o.get("group") or "core") != "core" or not o.get("id"):
            continue
        if s := _li_slug(links.get("linkedin") or ""):
            slugs.setdefault(s, []).append(o["id"])
        if links.get("website"):
            sites.setdefault(_place(links["website"]), []).append(o["id"])
    out: dict[str, list[str]] = {}
    for x in db.scalars(select(MedtechLink).where(MedtechLink.status == "ok", MedtechLink.platform == "linkedin")):
        out.setdefault(f"medtech-person-{x.person_id}" if x.person_id else f"medtech-org-{x.org_id}", []).extend(slugs.get(_li_slug(x.url) or "", []))
    for o in db.scalars(select(MedtechOrg).where(MedtechOrg.site_is_other.is_(False), MedtechOrg.website.is_not(None))):
        out.setdefault(f"medtech-org-{o.id}", []).extend(sites.get(_place(o.website), []))
    return {k: list(dict.fromkeys(v)) for k, v in out.items() if v}


def news_by_owner(db: Session, me) -> dict[str, list[dict]]:
    """Every story written so far from each person's and organization's own pages, newest first ("medtech-org-5" -> ...).
    "checked": a draft somebody opened, as on the review page (services/article_views.py)."""
    from app.models import GeneratedArticle, as_utc
    from app.services import article_views

    twins = _p24_twins(db)
    owners: dict[str, list[str]] = {}
    for mine, ids in twins.items():
        for i in ids:
            owners.setdefault(i, []).append(mine)
    rows = db.execute(
        select(DeskItem.org_id, GeneratedArticle.id, GeneratedArticle.headline, GeneratedArticle.status, GeneratedArticle.stream,
               GeneratedArticle.created_at, article_views.is_checked(me))
        .join(GeneratedArticle, GeneratedArticle.id == DeskItem.article_id)
        .where(or_(DeskItem.org_id.like("medtech-%"), DeskItem.org_id.in_(list(owners))))
        .order_by(GeneratedArticle.created_at.desc(), GeneratedArticle.id.desc())
    ).all()
    out: dict[str, dict[int, dict]] = {}  # by story: one written from a page and a post counts once
    for org_id, aid, headline, status, stream, created, seen in rows:
        story = {"id": aid, "headline": headline, "status": status, "checked": status == "draft" and bool(seen), "stream": stream,
                 "created_at": as_utc(created).isoformat()}
        for owner in owners.get(org_id, [org_id]):
            out.setdefault(owner, {}).setdefault(aid, story)
    return {k: list(v.values()) for k, v in out.items()}


# ---- websites ----------------------------------------------------------------------------------------------
def _read_date(url: str) -> datetime | None:
    from app.services.extract import fetch_and_extract
    from app.services.fetch.http import client

    try:
        with client() as http:
            page = fetch_and_extract(url, http)
    except Exception:  # noqa: BLE001 - without a date it is listed, not written by itself
        return None
    return page.published_at if page else None


def add_dates(db: Session, items: list[dict], per_feed_limit: int = DATED_PER_FEED, scan_limit: int = DATED_PER_SCAN) -> int:
    """Many small news pages give no dates, and undated news is never written by itself. The newest new links of each
    page are opened once to read their publish date."""
    bare = [i for i in items if not i.get("published_at") and not i.get("event_start")]
    known = set(db.scalars(select(DeskItem.url).where(DeskItem.url.in_([i["url"][:1500] for i in bare])))) if bare else set()
    todo, per_feed = [], {}
    for i in bare:
        n = per_feed.get(i["feed_id"], 0)
        if i["url"][:1500] in known or n >= per_feed_limit:
            continue
        per_feed[i["feed_id"]] = n + 1
        todo.append(i)
    todo = todo[:scan_limit]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, when in zip(todo, pool.map(lambda i: _read_date(i["url"]), todo)):
            i["published_at"] = when
    return sum(1 for i in todo if i["published_at"])


def step_scan(db: Session, run_errors: list, org_ids: set[str] | None = None) -> dict:
    """Read the organizations' news pages and feeds and list what is new on the MedTech desk."""
    from app.services import daily_desk, potomac24_scan

    orgs = [o for o in organizations(db) if o["feeds"] and (org_ids is None or o["id"] in org_ids)]
    if not orgs:
        return {"orgs": 0, "found": 0, "new": 0, "queued": 0, "older": 0, "duplicates": 0}
    db.commit()  # reading takes a few minutes: don't hold the database meanwhile
    result = potomac24_scan.scan(orgs)
    for f in [f for f in result["feeds"] if not f["ok"] and f.get("error") and "no items" not in f["error"]][:10]:
        run_errors.append({"step": "medtech_scan", "source": f["org_name"], "error": f["error"]})
    add_dates(db, result["items"])
    stats = daily_desk.collect(db, result, stream=STREAM)
    return {**stats, "orgs": len(orgs), "feeds": len(result["feeds"])}


def scan_due(db: Session) -> bool:
    row = db.get(AppSetting, SCANNED_KEY)
    if row is None or not row.value:
        return True
    return datetime.now(timezone.utc) - datetime.fromisoformat(row.value) >= timedelta(hours=get_settings().medtech_scan_hours)


def mark_scanned(db: Session) -> None:
    now = datetime.now(timezone.utc).isoformat()
    row = db.get(AppSetting, SCANNED_KEY)
    if row is None:
        db.add(AppSetting(key=SCANNED_KEY, value=now))
    else:
        row.value = now
    db.commit()


# ---- is it news? -------------------------------------------------------------------------------------------
NEWS_SYSTEM = """You pick stories for the Maryland MedTech pages of a regional news site. You get numbered posts and
web pages from Maryland medtech, health, research and startup organizations and the people who run them.
For each, decide whether it reports something specific and new that readers could be told as news: funding, a grant or
contract, an approval, a study or clinical result, a product or company launch, a partnership, a deal, an appointment,
an award, an opening, a report, or an upcoming event, program or deadline open to the public.
It must concern medtech, biotech, health, science, startups or the innovation economy.
NOT news: greetings, thank-yous, congratulations with no facts, team photos and parties, looking back on the year,
opinions, advice, motivation, a repeated advert, job adverts, a newsletter title alone, sports or campus life, menu
text, the bare title of a specialist journal paper with no result a general reader could follow, and spam such as
gambling.
Reply with JSON only: {"items": [{"n": 1, "news": true or false, "why": "a few plain words"}]}"""


def _mark(d: DeskItem, news: bool, why: str) -> None:
    d.extra = {**(d.extra or {}), "news_check": {"news": news, "why": why}}
    if not news and d.article_id is None:
        d.status, d.error = "skipped", f"Doesn't look like news{': ' + why if why else ''}. Press Write draft if it is."


def _text(d: DeskItem) -> str:
    note = (d.extra or {}).get("post") or {}
    return " ".join((note.get("text") or f"{d.title}. {d.summary or ''}").split())[:700]


def keep_news(db: Session, items: list[DeskItem]) -> list[DeskItem]:
    """The items worth writing. The others are marked "skipped" with the reason, and are never written by themselves.
    Each item is judged once. When no AI answers, nothing is held back."""
    from app.services.llm.router import LLMError, get_router

    for d in items:
        if "news_check" not in (d.extra or {}) and PAPER_RECORD.search(d.summary or ""):
            _mark(d, False, "a listed journal paper")
    db.commit()
    todo = [d for d in items if "news_check" not in (d.extra or {})]
    for n in range(0, len(todo), CHECK_BATCH):
        part = todo[n : n + CHECK_BATCH]
        user = "\n\n".join(f"{k}. {d.org_name} ({d.channel or 'website'}): {_text(d)}" for k, d in enumerate(part, 1))
        try:
            data, _ = get_router().complete_json("news_check", NEWS_SYSTEM, user)
        except LLMError as e:
            log.info("MedTech news check unavailable: %s", e)
            break
        answers = data.get("items") if isinstance(data, dict) else None
        for a in answers if isinstance(answers, list) else []:
            n_ = a.get("n") if isinstance(a, dict) else None
            if not isinstance(n_, int) or not 1 <= n_ <= len(part) or not isinstance(a.get("news"), bool):
                continue
            _mark(part[n_ - 1], a["news"], str(a.get("why") or "").strip()[:200])
        db.commit()
    return [d for d in items if ((d.extra or {}).get("news_check") or {}).get("news") is not False]


def step_write(db: Session, run_errors: list) -> dict:
    """The automatic run's MedTech drafts: check the waiting items, then write a few."""
    from app.services import daily_desk

    waiting = list(db.scalars(select(DeskItem).where(DeskItem.stream == STREAM, DeskItem.status == "queued").order_by(DeskItem.published_at.desc()).limit(60)))
    keep_news(db, waiting)
    return daily_desk.step_write(db, run_errors, get_settings().medtech_max_drafts_per_run, stream=STREAM)
