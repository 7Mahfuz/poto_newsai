"""People a post names, read from their LinkedIn profiles through Apify.

TEDCO's post "Congratulations to TEDCO's Marketing and Communications Intern, Maya Fisher, on earning her Master of
Science..." (draft 532, 2026-12-22) was too short for a story, but it links Maya Fisher's LinkedIn profile, and the
client's editor wrote the story from the two: the news from the post, who she is from her profile. The app now does
the same:

1. The people a post mentions: LinkedIn's post reader returns them as PROFILE_MENTION attributes (with the profile's
   address); profile links in a post's text count too. Posts stored before this was kept have neither: their public
   LinkedIn page (no sign-in needed) marks the mentions with ?trk=public_post-text, so it is read once instead.
2. Their profiles are read through HarvestAPI's LinkedIn Profile Scraper on Apify: no LinkedIn account or cookies,
   $0.004 a profile (no e-mail search: contact details are never asked for or kept), about 10 seconds. At most
   PER_POST people a post, all in one run. A profile read once is kept as a source and never paid for again.
3. Each profile becomes a source (headline, about, current role, experience, education, top skills): the writer uses
   it for who the person is, the post stays the news (social_posts.PEOPLE_NOTE).
"""

from __future__ import annotations

import html
import logging
import re
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import RawArticle, utcnow, as_utc
from app.services.extract import content_hash

log = logging.getLogger(__name__)

PER_POST = 3  # people whose profiles one post's story reads (a post congratulating ten founders: the first three)
KEEP = timedelta(days=30)  # a profile read this recently is used again as it is
RUN_TIMEOUT = 180
OUTLET = "LinkedIn profiles"

# A person's profile: linkedin.com/in/<public name or member id>. Not companies, schools or showcase pages.
_PROFILE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/([^/?#\s\"'<>]+)", re.I)
# The public post page: mentions in the post's own text carry trk=public_post-text (comments' authors don't).
_MENTION_A = re.compile(r'<a\b[^>]*href="(https://[a-z]+\.linkedin\.com/in/[^"?]+)\?trk=public_post-text[^"]*"[^>]*>(.*?)</a>',
                        re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def configured() -> bool:
    from app.services import social_posts

    return get_settings().desk_read_profiles and social_posts.configured()


def is_profile(url: str | None) -> bool:
    return bool(_PROFILE.match(url or ""))


def profile_url(url: str) -> str | None:
    """https://www.linkedin.com/in/<id> for any address of a person's profile (country subdomain, tracking query)."""
    m = _PROFILE.match(url or "")
    return f"https://www.linkedin.com/in/{m.group(1)}" if m else None


def _add(out: list[dict], name: str | None, url: str | None) -> None:
    url = profile_url(url or "")
    if url and all(p["url"].lower() != url.lower() for p in out):
        out.append({"name": " ".join((name or "").split())[:200] or None, "url": url})


def mentions(item: dict, text: str) -> list[dict]:
    """[{name, url}] of the people a LinkedIn post item mentions (its PROFILE_MENTION attributes), then profile links
    in its text, in order, each once."""
    out: list[dict] = []
    for attr in item.get("contentAttributes") or []:
        if not isinstance(attr, dict) or attr.get("type") != "PROFILE_MENTION":
            continue
        prof = attr.get("profile") or {}
        name = " ".join(x for x in (prof.get("firstName"), prof.get("lastName")) if x)
        if not name and isinstance(attr.get("start"), int) and isinstance(attr.get("length"), int):
            name = text[attr["start"]:attr["start"] + attr["length"]]
        _add(out, name, prof.get("linkedinUrl") or attr.get("hyperlink"))
    for url in _PROFILE.finditer(text or ""):
        _add(out, None, url.group(0))
    return out


def in_text(*texts: str) -> list[dict]:
    """Profile links written out in a post's text (a Facebook post naming someone's LinkedIn page)."""
    out: list[dict] = []
    for t in texts:
        for m in _PROFILE.finditer(t or ""):
            _add(out, None, m.group(0))
    return out


def from_public_page(post_url: str) -> list[dict] | None:
    """The people a LinkedIn post mentions, read from its public page: for posts stored before mentions were kept.
    None when the page can't be read (LinkedIn asks for a sign-in, or isn't reachable): try again next time."""
    from app.services.fetch.http import client

    if "linkedin.com/" not in (post_url or ""):
        return []
    try:
        with client() as http:
            r = http.get(post_url, follow_redirects=True)
    except httpx.HTTPError as e:
        log.info("Couldn't open the LinkedIn post %s for its mentions: %s", post_url, e)
        return None
    if r.status_code != 200 or "linkedin.com/posts/" not in str(r.url) and "linkedin.com/feed/" not in str(r.url):
        log.info("LinkedIn post %s answered %s (%s): mentions not read", post_url, r.status_code, r.url)
        return None
    out: list[dict] = []
    for href, label in _MENTION_A.findall(r.text):
        _add(out, html.unescape(_TAG.sub("", label)).strip(), href)
    return out


# ---- Reading profiles -----------------------------------------------------------------------------------------
def _date(d) -> str:
    return (d or {}).get("text") or "" if isinstance(d, dict) else str(d or "")


def _span(entry: dict) -> str:
    start, end = _date(entry.get("startDate")), _date(entry.get("endDate"))
    return entry.get("period") or (f"{start} - {end}" if start or end else "")


def profile_text(p: dict, news: str = "") -> str:
    """The profile as a source's text: what a reader of the public profile sees, without contact details. Schools the
    news names are left out of its education: the news says which degree it is, and profiles name degrees their own
    way (Maya Fisher's "Master of Science in Strategic Communications" is "Master's Degree, Business/Corporate
    Communications" there), which writers took for a second degree."""
    name = " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x) or "This person"
    lines = [f"LinkedIn profile of {name}."]
    if p.get("headline"):
        lines.append(f"Headline: {p['headline']}")
    loc = (p.get("location") or {}).get("linkedinText") if isinstance(p.get("location"), dict) else None
    if loc:
        lines.append(f"Location: {loc}")
    if (p.get("about") or "").strip():
        lines += ["", "About:", p["about"].strip()]
    # The current role in full; earlier ones by title only (not the employers: a story about the news needs the
    # person's line of work, not where else they worked).
    current = p.get("currentPosition") or [j for j in p.get("experience") or [] if _date(j.get("endDate")) == "Present"]
    keys = {(j.get("position"), j.get("companyName")) for j in current}
    if current:
        lines += ["", "Current role:"]
        for j in current[:2]:
            what = ", ".join(x for x in (j.get("position"), j.get("companyName")) if x)
            when = _date(j.get("startDate"))
            lines.append(f"- {what}{f' (since {when})' if when else ''}")
            if (j.get("description") or "").strip():
                lines.append("  " + " ".join(re.sub(r"^\s*\d+\.\s*", "", ln) for ln in j["description"].splitlines() if ln.strip()))
    earlier = list(dict.fromkeys(j.get("position") for j in p.get("experience") or []
                                 if j.get("position") and (j.get("position"), j.get("companyName")) not in keys))
    if earlier:
        lines += ["", "Earlier roles: " + "; ".join(earlier[:5])]
    low = (news or "").lower()
    schools = [e for e in p.get("education") or p.get("profileTopEducation") or []
               if not (e.get("schoolName") and e["schoolName"].lower() in low)]
    if schools:
        lines += ["", "Education:"]
        for e in schools[:4]:
            what = ", ".join(x for x in (e.get("degree"), e.get("fieldOfStudy"), e.get("schoolName")) if x)
            when = _span(e)
            lines.append(f"- {what}{f' ({when})' if when else ''}")
    for key, label in (("honorsAndAwards", "Honors and awards"), ("certifications", "Certifications")):
        got = [x.get("title") or x.get("name") for x in p.get(key) or [] if isinstance(x, dict)]
        if any(got):
            lines += ["", f"{label}: " + "; ".join(g for g in got if g)]
    if p.get("topSkills"):
        lines += ["", "Top skills: " + ", ".join(str(s) for s in p["topSkills"][:8])]
    return "\n".join(lines)


def _title(p: dict) -> str:
    name = " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x) or "LinkedIn profile"
    return f"{name}: {p['headline']}" if p.get("headline") else name


def _run(urls: list[str]) -> dict[str, dict]:
    """{asked address: profile} for the profiles Apify could read. Tokens are tried in turn."""
    from app.services import social_posts

    s = get_settings()
    payload = {"profileScraperMode": "Profile details no email ($4 per 1k)", "urls": urls}
    for token in social_posts.tokens():
        try:
            with social_posts._apify(token) as http:
                items = social_posts.run_actor(http, s.apify_profile_actor, payload, max_items=len(urls),
                                               timeout_secs=RUN_TIMEOUT, memory_mb=256)
            break
        except social_posts.TokenUnusable:
            continue
        except social_posts.SocialError as e:
            log.info("Apify couldn't read the profiles %s: %s", urls, e)
            return {}
    else:
        return {}
    wanted = {profile_url(u).lower(): u for u in urls}
    out: dict[str, dict] = {}
    for it in items:
        asked = (it.get("originalQuery") or {}).get("url") if isinstance(it.get("originalQuery"), dict) else None
        for cand in (asked, it.get("linkedinUrl"), f"https://www.linkedin.com/in/{it.get('id')}",
                     f"https://www.linkedin.com/in/{it.get('publicIdentifier')}"):
            key = (profile_url(cand or "") or "").lower()
            if key in wanted and (it.get("firstName") or it.get("headline")):
                out[wanted[key]] = it
                break
    return out


def _kept(db: Session, person: dict) -> RawArticle | None:
    for url in (person.get("read_url"), person["url"]):
        raw = db.scalar(select(RawArticle).where(RawArticle.url == url)) if url else None
        if raw is not None and raw.text and as_utc(raw.fetched_at) > utcnow() - KEEP:
            return raw
    return None


def read(db: Session, people: list[dict], news: str = "") -> tuple[list[RawArticle], list[dict]]:
    """Sources for these people's profiles (at most PER_POST), and a row per person for the Review page
    ({url, title, linked, outcome: person | unreadable, why}). Profiles already read are used again; the rest are
    read in one Apify run. Each person dict gets "read_url" (the profile's public address) once read. `news`: the
    post's text (see profile_text)."""
    from app.services.picked import Pick, _source_for

    people = people[:PER_POST]
    if not people:
        return [], []
    got: dict[str, RawArticle] = {}
    for p in people:
        raw = _kept(db, p)
        if raw is not None:
            got[p["url"]] = raw
    todo = [p["url"] for p in people if p["url"] not in got]
    if todo and configured():
        found = _run(todo)
        src = _source_for(db, Pick(url=todo[0], title="", outlet=OUTLET, category="Business")) if found else None
        for asked, prof in found.items():
            url = (profile_url(prof.get("linkedinUrl") or "") or asked)[:1500]
            text = profile_text(prof, news)
            raw = db.scalar(select(RawArticle).where(RawArticle.url == url))
            if raw is None:
                raw = RawArticle(source_id=src.id, url=url, title=_title(prof)[:800], status="picked")
                raw.source = src
                db.add(raw)
            raw.title, raw.text, raw.content_hash, raw.fetched_at = _title(prof)[:800], text, content_hash(text), utcnow()
            raw.feed_summary = (prof.get("headline") or "")[:1000] or None
            db.flush()
            got[asked] = raw
    rows = []
    for p in people:
        raw = got.get(p["url"])
        if raw is not None:
            p["read_url"] = raw.url
        why = "" if raw else ("Reading LinkedIn profiles is off (DESK_READ_PROFILES)." if not configured()
                              else "Apify couldn't read this profile.")
        rows.append({"url": raw.url if raw else p["url"], "short": None, "linked": True, "document": False,
                     "title": (raw.title if raw else f"{p.get('name') or 'A person'}'s LinkedIn profile")[:300],
                     "outcome": "person" if raw else "unreadable", "why": why})
    return [r for p in people if (r := got.get(p["url"])) is not None], rows
