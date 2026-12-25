"""Maryland MedTech: the people of Ecphora Capital's "Who's Who of Maryland MedTech", their organizations and every
public social page of both.

Collecting follows the links, four steps, each doing only what is still missing (so running it again costs nothing
extra unless the directory has new people):

1. The directory page (ecphoracapital.com/whos-who): 7 sections of people with photo, role, what they are known for,
   LinkedIn profile, organization and its website. Free.
2. Each person's public LinkedIn profile, through HarvestAPI's scraper on Apify (as fetch/linkedin_profiles.py: no
   LinkedIn account, no e-mail or phone asked for or kept). $0.004 a profile. A free Apify plan allows 10 profiles a
   run and one run at a time.
3. Each organization's website: its social pages, news page and feed, description and logo. Free; sites that refuse
   the app are read through Apify (fetch/apify_reader.py, a fraction of a cent each). The LinkedIn page of an
   organization whose site links none comes from its person's work history.
4. People's other accounts (X, Facebook, Instagram ...) and their biography on the organization's site, by web search
   (DuckDuckGo, free). LinkedIn doesn't give these. Accounts found by name may be someone else's: they are marked
   "check" until an editor confirms them.

Editors add, change and remove people and organizations too (add_person, edit_person ...). An update never undoes that:
fields they set stay (`edited`), what they removed stays away (`hidden`). Someone they add is read the same way, alone.

Sites are marked when they name another organization: Harpoon Medical's link goes to Edwards, which bought it.
"""

from __future__ import annotations

import base64
import html as html_lib
import logging
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.db import SessionLocal
from app.models import AppSetting, MedtechLink, MedtechOrg, MedtechPerson, Upload, utcnow

log = logging.getLogger(__name__)

DIRECTORY_URL = "https://ecphoracapital.com/whos-who/"
STATE_KEY = "medtech_collect"
SECTIONS_KEY = "medtech_sections"
PROFILE_BATCH = 10  # a free Apify plan's limit per run; runs go one after another (its other limit)
PROFILE_USD = 0.004
SITE_WORKERS = 6
MAX_PHOTO = 2_000_000
SOCIAL = ("linkedin", "x", "facebook", "instagram", "youtube", "tiktok", "threads", "bluesky", "vimeo", "medium", "flickr", "github")
PLATFORMS = (*SOCIAL, "website", "bio", "news", "feed")

session_factory = SessionLocal  # tests point this at their own database
_lock = threading.Lock()


class MedtechError(ValueError):
    """A message for the editor."""


def _clean(text: str | None) -> str:
    return " ".join(html_lib.unescape(text or "").split())


# ---- Social links ---------------------------------------------------------------------------------------------
_HANDLE = re.compile(r"^@?[A-Za-z0-9_.\-]{2,100}$")
_NOT_X = {"share", "intent", "home", "search", "hashtag", "i", "explore", "login", "privacy", "tos", "about", "settings", "messages"}
_NOT_FB = {"sharer", "sharer.php", "share", "share.php", "dialog", "plugins", "policy.php", "login", "login.php", "events", "hashtag",
           "photo", "photo.php", "photos", "watch", "help", "privacy", "tr", "groups", "legal", "reel", "story.php", "permalink.php", "home.php",
           "marketplace", "business", "public"}
_NOT_IG = {"p", "reel", "reels", "explore", "accounts", "stories", "tv", "about", "legal", "popular"}
_NOT_YT = {"watch", "playlist", "embed", "results", "shorts", "live", "feed", "redirect", "t", "about", "premium", "howyoutubeworks", "hashtag"}
_NOT_MD = {"p", "m", "tag", "about", "me", "search", "topic", "@", "policy"}


def social_link(url: str | None) -> tuple[str, str] | None:
    """(platform, clean address) when `url` is an account's own page; None for share buttons, single posts, videos,
    sign-in pages and every other site. LinkedIn: organizations' pages and people's profiles."""
    url = html_lib.unescape((url or "").strip())
    if url.startswith("//"):
        url = "https:" + url
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not host:
        return None
    host = re.sub(r"^(www|m|mobile|web|[a-z]{2}|[a-z]{2}-[a-z]{2})\.", "", host)
    seg = [s for s in u.path.split("/") if s]
    first = seg[0].lower() if seg else ""
    if host == "linkedin.com":
        if len(seg) >= 2 and first in ("company", "school", "showcase", "in"):
            return "linkedin", f"https://www.linkedin.com/{first}/{seg[1]}"
        return None
    if host in ("x.com", "twitter.com"):
        if len(seg) == 1 and first not in _NOT_X and re.fullmatch(r"@?\w{1,15}", seg[0]):
            return "x", f"https://x.com/{seg[0].lstrip('@')}"
        return None
    if host in ("facebook.com", "fb.com"):
        if first == "profile.php":
            pid = (parse_qs(u.query).get("id") or [""])[0]
            return ("facebook", f"https://www.facebook.com/profile.php?id={pid}") if pid.isdigit() else None
        if first in ("people", "pages", "pg", "p"):
            return ("facebook", "https://www.facebook.com/" + "/".join(seg[:3])) if len(seg) >= 2 else None
        if seg and first not in _NOT_FB and _HANDLE.match(seg[0]) and (len(seg) == 1 or seg[1].lower() in ("about", "home", "info")):
            return "facebook", f"https://www.facebook.com/{seg[0]}"
        return None
    if host == "instagram.com":
        if len(seg) == 1 and first not in _NOT_IG and _HANDLE.match(seg[0]):
            return "instagram", f"https://www.instagram.com/{seg[0]}"
        return None
    if host == "youtube.com":
        if first in ("channel", "c", "user") and len(seg) >= 2:
            return "youtube", f"https://www.youtube.com/{first}/{seg[1]}"
        if seg and (seg[0].startswith("@") or (len(seg) == 1 and first not in _NOT_YT and _HANDLE.match(seg[0]))):
            return "youtube", f"https://www.youtube.com/{seg[0]}"
        return None
    if host == "tiktok.com":
        return ("tiktok", f"https://www.tiktok.com/{seg[0]}") if len(seg) == 1 and seg[0].startswith("@") else None
    if host in ("threads.net", "threads.com"):
        return ("threads", f"https://www.threads.com/{seg[0]}") if len(seg) == 1 and seg[0].startswith("@") else None
    if host == "bsky.app":
        return ("bluesky", f"https://bsky.app/profile/{seg[1]}") if len(seg) == 2 and first == "profile" else None
    if host == "vimeo.com":
        return ("vimeo", f"https://vimeo.com/{seg[0]}") if len(seg) == 1 and not seg[0].isdigit() and _HANDLE.match(seg[0]) else None
    if host == "medium.com":
        return ("medium", f"https://medium.com/{seg[0]}") if len(seg) == 1 and first not in _NOT_MD else None
    if host == "flickr.com":
        return ("flickr", f"https://www.flickr.com/{first}/{seg[1]}") if len(seg) >= 2 and first in ("photos", "people") else None
    if host == "github.com":
        return ("github", f"https://github.com/{seg[0]}") if len(seg) == 1 and _HANDLE.match(seg[0]) else None
    return None


# ---- 1. The directory -------------------------------------------------------------------------------------------
_CREDENTIAL = re.compile(r"^(ph\.?d|m\.?d|mph|mba|ma|ms|msc|jd|rn|do|dsc|scd|pharmd|esq|cpa|facs|facep)\.?$", re.I)


def split_name(name: str) -> tuple[str, str | None]:
    """ "Melinda Hamer, MD, MPH" -> ("Melinda Hamer", "MD, MPH")."""
    parts = [p.strip() for p in _clean(name).split(",")]
    creds = []
    while len(parts) > 1 and _CREDENTIAL.match(parts[-1]):
        creds.insert(0, parts.pop())
    return ", ".join(parts), ", ".join(creds) or None


def person_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", split_name(name)[0].lower().replace("’", "").replace("'", "")).strip("-")[:300]


def org_key(name: str, website: str | None) -> str:
    u = urlparse(website or "")
    place = re.sub(r"^www\.", "", (u.hostname or "").lower()) + u.path.rstrip("/").lower()
    return f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:200]}|{place[:190]}"


def parse_directory(page: str) -> dict:
    """{"sections": [{key, title, note}], "people": [...]} of the Who's Who page. Raises MedtechError when the page
    no longer looks like the directory (so a redesign never empties the tables)."""
    soup = BeautifulSoup(page, "lxml")

    def text(node, css: str) -> str | None:
        found = node.select_one(css)
        return _clean(found.get_text(" ")) or None if found else None

    sections, people = [], []
    for sec in soup.select("section.sec"):
        cards = sec.select("article.card")
        if not cards:
            continue
        key = (sec.get("id") or f"section-{len(sections) + 1}")[:40]
        sections.append({"key": key, "title": text(sec, "h2") or key, "note": text(sec, ".secnote")})
        for card in cards:
            nm = card.select_one(".nm")
            name = _clean(nm.get_text(" ")) if nm else ""
            if not name:
                continue
            org = card.select_one(".org")
            img = card.select_one("img")
            href = nm.get("href") if nm else None
            linked = social_link(href)
            plain, creds = split_name(name)
            people.append({
                "key": person_key(name), "name": plain, "credentials": creds, "section": key, "position": len(people),
                "role": text(card, ".role"), "known_for": text(card, ".what"),
                "linkedin": linked[1] if linked and linked[0] == "linkedin" else None,
                "org": _clean(org.get_text(" ")) if org else None, "org_url": org.get("href") if org else None,
                "photo": (img.get("src") or img.get("data-src")) if img else None,
            })
    if len(people) < 10:
        raise MedtechError("The Who's Who page looks different now: no list of people was found on it. Nothing was changed.")
    return {"sections": sections, "people": people}


def _get_page(url: str) -> tuple[str, str]:
    """(html, final address) read directly. Raises on any refusal."""
    from app.services.fetch.http import client, polite_get

    with client() as http:
        r = polite_get(http, url)
    if r.status_code != 200:
        raise MedtechError(f"The site answered HTTP {r.status_code}.")
    return r.text, str(r.url)


def _photo(src: str | None) -> tuple[bytes, str] | None:
    """The photo written into the page (data: address). Pictures linked elsewhere are not copied."""
    m = re.match(r"data:(image/(?:jpeg|png|webp));base64,(.+)", src or "", re.S)
    if not m:
        return None
    try:
        data = base64.b64decode(m.group(2))
    except ValueError:
        return None
    return (data, m.group(1)) if 0 < len(data) <= MAX_PHOTO else None


def add_link(db: Session, *, person_id: int | None = None, org_id: int | None = None, platform: str, url: str, found_on: str,
             evidence: str | None = None, status: str = "ok") -> bool:
    """Add a link once. One an editor removed stays removed; a "check" one found again on a sure source becomes ok."""
    q = select(MedtechLink).where(func.lower(MedtechLink.url) == url.lower())
    q = q.where(MedtechLink.person_id == person_id) if person_id else q.where(MedtechLink.org_id == org_id)
    have = db.scalar(q)
    if have is not None:
        if have.status == "check" and status == "ok":
            have.status, have.found_on, have.evidence = "ok", found_on, evidence
        return False
    db.add(MedtechLink(person_id=person_id, org_id=None if person_id else org_id, platform=platform, url=url[:1000],
                       found_on=found_on, evidence=(evidence or "")[:1000] or None, status=status))
    db.flush()
    return True


def save_directory(db: Session, found: dict) -> dict:
    """Store the directory: new people and organizations are added, known ones updated, people no longer in it are
    kept but marked. Returns counts."""
    orgs = {o.key: o for o in db.scalars(select(MedtechOrg))}
    people = {p.key: p for p in db.scalars(select(MedtechPerson))}
    seen, new_people, new_orgs = set(), 0, 0
    for row in found["people"]:
        org = None
        if row["org"]:
            key = org_key(row["org"], row["org_url"])
            org = orgs.get(key)
            if org is None:
                org = orgs[key] = MedtechOrg(key=key, name=row["org"][:300], website=(row["org_url"] or "")[:1000] or None)
                db.add(org)
                new_orgs += 1
            db.flush()
        p = people.get(row["key"])
        if p is None:
            p = people[row["key"]] = MedtechPerson(key=row["key"], name=row["name"], section=row["section"])
            db.add(p)
            new_people += 1
        p.position, p.listed = row["position"], True
        given = {"name": row["name"], "credentials": row["credentials"], "section": row["section"], "role": row["role"],
                 "known_for": row["known_for"], "org_id": org.id if org else None}
        for field, value in given.items():
            if field not in (p.edited or []):
                setattr(p, field, value)
        photo = _photo(row["photo"]) if "photo_id" not in (p.edited or []) else None
        if photo:
            old = db.get(Upload, p.photo_id) if p.photo_id else None
            if old is None or old.data != photo[0]:
                up = Upload(id=uuid.uuid4().hex, filename=f"{row['key'][:280]}.{photo[1].split('/')[1]}", content_type=photo[1],
                            size=len(photo[0]), data=photo[0])
                db.add(up)
                p.photo_id = up.id
                if old is not None:
                    db.delete(old)
        db.flush()
        if row["linkedin"]:
            add_link(db, person_id=p.id, platform="linkedin", url=row["linkedin"], found_on="directory", evidence=DIRECTORY_URL)
        seen.add(row["key"])
    gone = 0
    for key, p in people.items():
        if key not in seen and p.listed and p.added_by == "directory":
            p.listed = False
            gone += 1
    theirs = {s["key"] for s in found["sections"]}
    _put(db, SECTIONS_KEY, found["sections"] + [s for s in sections(db) if s.get("own") and s["key"] not in theirs])
    db.commit()
    return {"people": len(seen), "new_people": new_people, "new_orgs": new_orgs, "no_longer_listed": gone}


# ---- 2. LinkedIn profiles -----------------------------------------------------------------------------------------
def _when(d) -> str | None:
    return (d.get("text") or None) if isinstance(d, dict) else (str(d) if d else None)


def _company_page(url: str | None) -> str | None:
    link = social_link(url)
    return link[1] if link and "/in/" not in link[1] else None


def _job(j: dict) -> dict:
    return {"title": j.get("position"), "company": j.get("companyName"), "company_linkedin": _company_page(j.get("companyLinkedinUrl")),
            "start": _when(j.get("startDate")), "end": _when(j.get("endDate")), "location": j.get("location"),
            "description": (j.get("description") or "").strip()[:1500] or None}


def _titles(items, *keys) -> list[dict]:
    out = []
    for x in items or []:
        if isinstance(x, dict) and (title := x.get("title") or x.get("name")):
            out.append({"title": title, **{k: v for k in keys if (v := x.get(k)) and isinstance(v, (str, int))}})
    return out[:40]


def profile_fields(p: dict) -> dict:
    """What we keep of a public LinkedIn profile: career, education and recognition. Not kept: e-mail addresses,
    recommendations by and about others, the people LinkedIn suggests next to it, and the reader's own fields."""
    jobs = [_job(j) for j in p.get("experience") or [] if isinstance(j, dict)]
    current = [_job(j) for j in p.get("currentPosition") or [] if isinstance(j, dict)] or [j for j in jobs if j["end"] == "Present"]
    loc = p.get("location")
    return {
        "headline": _clean(p.get("headline")) or None,
        "location": (loc.get("linkedinText") if isinstance(loc, dict) else loc) or None,
        "about": (p.get("about") or "").strip() or None,
        "followers": p.get("followerCount") if isinstance(p.get("followerCount"), int) else None,
        "profile": {
            "name": " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x),
            "current": current, "experience": jobs,
            "education": [{"school": e.get("schoolName"), "degree": e.get("degree"), "field": e.get("fieldOfStudy"),
                           "period": e.get("period") or " - ".join(x for x in (_when(e.get("startDate")), _when(e.get("endDate"))) if x) or None}
                          for e in p.get("education") or [] if isinstance(e, dict)],
            "skills": [s["name"] for s in p.get("skills") or [] if isinstance(s, dict) and s.get("name")][:30],
            "honors": _titles(p.get("honorsAndAwards"), "issuedBy", "issuedAt"),
            "certifications": _titles(p.get("certifications"), "issuedBy", "issuedAt"),
            "publications": _titles(p.get("publications"), "publishedAt", "link"),
            "patents": _titles(p.get("patents"), "number", "issuedAt"),
            "volunteering": [{"title": v.get("role") or v.get("position"), "org": v.get("organizationName") or v.get("companyName")}
                             for v in p.get("volunteering") or [] if isinstance(v, dict) and (v.get("role") or v.get("position"))][:20],
        },
    }


def _read_profiles(urls: list[str]) -> dict[str, dict]:
    """{asked address: profile} for at most PROFILE_BATCH profiles (one Apify run)."""
    from app.services.fetch import linkedin_profiles

    return linkedin_profiles._run(urls)


def _linkedin_of(db: Session, person_id: int) -> str | None:
    return db.scalar(select(MedtechLink.url).where(MedtechLink.person_id == person_id, MedtechLink.platform == "linkedin",
                                                   MedtechLink.status != "removed").order_by(MedtechLink.id))


@dataclass
class Only:
    """Read just this person and/or organization, also when they were read before."""

    person_id: int | None = None
    org_id: int | None = None


def _people_todo(db: Session, unread, only: Only | None):
    q = select(MedtechPerson).where(MedtechPerson.hidden.is_(False)).order_by(MedtechPerson.position, MedtechPerson.id)
    q = q.where(MedtechPerson.id == (only.person_id or 0)) if only else q.where(unread, MedtechPerson.listed.is_(True))
    return db.scalars(q).all()


def _orgs_todo(db: Session, only: Only | None = None):
    q = select(MedtechOrg).where(MedtechOrg.website.is_not(None), MedtechOrg.hidden.is_(False)).order_by(MedtechOrg.id)
    return db.scalars(q.where(MedtechOrg.id == (only.org_id or 0)) if only else q.where(MedtechOrg.site_read_at.is_(None))).all()


def _need_profile(db: Session, only: Only | None = None) -> list[tuple[MedtechPerson, str]]:
    todo = _people_todo(db, MedtechPerson.profile_read_at.is_(None), only)
    return [(p, url) for p in todo if (url := _linkedin_of(db, p.id))]


def read_profiles(db: Session, progress, only: Only | None = None) -> dict:
    from app.services import social_posts

    todo = _need_profile(db, only)
    if not todo:
        return {"profiles": 0}
    if not social_posts.configured():
        raise MedtechError("Reading LinkedIn profiles needs an Apify token (APIFY_TOKEN).")
    done = failed_runs = 0
    for i in range(0, len(todo), PROFILE_BATCH):
        batch = todo[i:i + PROFILE_BATCH]
        progress(f"Reading LinkedIn profiles ({i + 1}–{i + len(batch)} of {len(todo)})", i, len(todo))
        got = _read_profiles([url for _, url in batch])
        for p, url in batch:
            raw = got.get(url)
            if raw is None:
                p.profile_error = "LinkedIn's profile couldn't be read this time."
                continue
            for k, v in profile_fields(raw).items():
                setattr(p, k, v)
            p.location = (p.location or "")[:200] or None
            p.profile_read_at, p.profile_error = utcnow(), None
            done += 1
        db.commit()
        failed_runs = 0 if got else failed_runs + 1
        if failed_runs == 2:  # out of credit, or Apify refuses: the rest would fail the same way
            raise MedtechError(f"Apify stopped answering after {done} LinkedIn profiles (its monthly credit may be used up, see "
                               "Settings > Apify tokens). Press Update again later: it carries on where it stopped.")
    return {"profiles": done, "profiles_missing": len(todo) - done}


# ---- 3. Organizations' websites -----------------------------------------------------------------------------------
_NEWS = re.compile(r"(latest |our |in the |company |recent )?(news|newsroom|press|press releases|news (&|and) (events|media|updates|press)|"
                   r"media releases|blog|insights|press room)", re.I)
_GENERIC = {"the", "of", "and", "for", "inc", "llc", "center", "institute", "institutes", "national", "ventures", "venture", "capital", "medical",
            "health", "technology", "technologies", "university", "maryland", "fund", "innovation", "group", "association", "department",
            "research", "park", "labs", "lab", "foundation", "system", "partners", "company", "office", "region", "hub", "stem", "science",
            "solutions", "diagnostics", "development", "corporation", "investment", "global"}


def _shortens(label: str, words: list[str]) -> bool:
    """Whether `label` is made of the beginnings of the name's words in order: ainq = A(udacious) Inq(uiry)."""
    if not label:
        return True
    return any(_shortens(label[n:], words[i + 1:]) for i, w in enumerate(words) for n in range(1, len(w) + 1) if label.startswith(w[:n]))


def names_match(name: str, *seen: str | None) -> bool:
    """Whether a website's own words (title, site name, address) name the organization: a distinctive word of the
    name, its initials, or the beginnings of its words."""
    have = re.sub(r"[^a-z0-9]+", " ", " ".join(s or "" for s in seen).lower())
    squeezed = have.replace(" ", "")
    words = re.findall(r"[a-z0-9]+", name.lower())
    initials = "".join(w[0] for w in words if w not in ("of", "the", "and", "for"))
    if len(initials) >= 3 and re.search(rf"\b{re.escape(initials)}", have):
        return True
    if len(words) > 1 and any(3 <= len(s) <= 8 and s not in _GENERIC and s[0] == words[0][0] and _shortens(s, words) for s in have.split()):
        return True
    special = [w for w in words if len(w) >= 3 and w not in _GENERIC]
    if special:
        return any(w in squeezed for w in special)
    return all(w in squeezed for w in words if len(w) >= 3)  # only general words ("Maryland Department of Commerce")


def _short_title(title: str | None) -> str | None:
    """The name in a page title: "Specialty EHR Software | Net Health" -> "Net Health"."""
    parts = [p.strip() for p in re.split(r"\s+[|–—-]\s+", title or "") if len(p.strip()) > 2]
    parts = [p for p in parts if not re.fullmatch(r"home ?page|home|welcome", p, re.I)] or parts
    return min(reversed(parts), key=len) if parts else None


def parse_site(page: str, url: str, org_name: str) -> dict:
    """What a home page says about its organization: {"links": [(platform, url)], "site_name", "site_is_other",
    "description", "logo_url"}."""
    from app.services import org_images

    soup = BeautifulSoup(page, "lxml")

    def meta(*names: str) -> str | None:
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and _clean(tag.get("content")):
                return _clean(tag["content"])
        return None

    links: list[tuple[str, str]] = []

    def add(platform: str, link: str) -> None:
        if all(link.lower() != have.lower() for _, have in links):
            links.append((platform, link))

    news: list[tuple[int, str]] = []
    host = re.sub(r"^www\.", "", urlparse(url).hostname or "")
    for a in soup.find_all("a", href=True):
        social = social_link(a["href"])
        if social:
            if "linkedin.com/in/" not in social[1]:  # staff profiles
                add(*social)
            continue
        label = _clean(a.get_text(" "))
        if _NEWS.fullmatch(label):
            target = urljoin(url, a["href"]).split("#")[0]
            if target.startswith("http") and target.rstrip("/") != url.split("#")[0].rstrip("/"):
                same = (urlparse(target).hostname or "").endswith(host)
                first = 0 if re.search(r"news|press", label, re.I) else 1
                news.append((first + (0 if same else 2), target))
    # Social pages listed for search engines ("sameAs") when the page draws its icons with scripts.
    for tag in soup.find_all("script", type="application/ld+json"):
        for link in re.findall(r'https?:(?:\\?/){2}[^"\s]+', tag.string or ""):
            social = social_link(link.replace("\\/", "/"))
            if social and "linkedin.com/in/" not in social[1]:
                add(*social)
    if news:
        add("news", min(news, key=lambda n: (n[0], len(n[1])))[1])
    for tag in soup.find_all("link", type=re.compile(r"application/(rss|atom)\+xml", re.I)):
        feed = urljoin(url, tag.get("href") or "")
        if feed.startswith("http") and "comments" not in feed.lower():
            add("feed", feed)
            break
    title = _clean(soup.title.get_text(" ")) if soup.title else None
    site_name = _short_title(meta("og:site_name") or title)
    # The page's own address, not the one that led here: protenus.com now opens bluesight.com.
    own = soup.find("link", rel="canonical")
    own_host = urlparse(urljoin(url, (own.get("href") if own else "") or "")).hostname or urlparse(url).hostname
    if own is None:  # no address given: the one nearly all of its links lead to
        hosts = [h for a in soup.find_all("a", href=True) if (h := urlparse(urljoin(url, a["href"])).hostname)]
        top = max(set(hosts), key=hosts.count) if hosts else None
        if top and hosts.count(top) >= 10 and hosts.count(top) > 0.6 * len(hosts):
            own_host = top
    other = not names_match(org_name, title, meta("og:site_name"), own_host)
    return {"links": links, "site_name": (site_name or "")[:300] or None, "site_is_other": other,
            "description": (meta("og:description", "description", "twitter:description") or "")[:2000] or None,
            "logo_url": ((org_images.parse(page, url).get("logo") or "")[:1500] or None)}


def _read_direct(website: str) -> tuple[str, str] | str:
    try:
        return _get_page(website)
    except Exception as e:  # noqa: BLE001 - read through Apify next; the reason is kept for the editor
        return str(e) if isinstance(e, MedtechError) else f"Couldn't open it ({type(e).__name__})."


def _read_blocked(urls: list[str]) -> dict[str, str]:
    """{address: html} of sites that refused the app, through Apify."""
    from app.services.fetch import apify_reader

    raw, _ = apify_reader.fetch(urls, per_run=30)
    return {u: data.decode("utf-8", errors="replace") for u, (data, ctype) in raw.items() if "html" in ctype}


def _store_site(db: Session, org: MedtechOrg, page: str, url: str) -> int:
    found = parse_site(page, url, org.name)
    org.site_name, org.site_is_other = found["site_name"], found["site_is_other"]
    org.logo_url = found["logo_url"]
    if "description" not in (org.edited or []):
        org.description = found["description"]
    org.site_read_at, org.site_error = utcnow(), None
    return sum(add_link(db, org_id=org.id, platform=p, url=u, found_on="website", evidence=url) for p, u in found["links"])


def read_sites(db: Session, progress, only: Only | None = None) -> dict:
    todo = _orgs_todo(db, only)
    links = 0
    refused: list[MedtechOrg] = []
    if todo:
        progress(f"Opening {len(todo)} organization websites", 0, len(todo))
        with ThreadPoolExecutor(SITE_WORKERS) as pool:
            for n, (org, got) in enumerate(zip(todo, pool.map(_read_direct, [o.website for o in todo])), 1):
                if isinstance(got, str):
                    org.site_error = got
                    refused.append(org)
                else:
                    links += _store_site(db, org, *got)
                db.commit()
                progress(f"Reading organization websites: {org.name}", n, len(todo))
        if refused:
            progress(f"Reading {len(refused)} websites that refuse programs, through Apify", len(todo) - len(refused), len(todo))
            pages = _read_blocked([o.website for o in refused])
            for org in refused:
                if page := pages.get(org.website):
                    links += _store_site(db, org, page, org.website)
            db.commit()
    links += _org_pages_from_careers(db)
    return {"sites": sum(1 for o in todo if o.site_read_at), "sites_missing": sum(1 for o in todo if not o.site_read_at), "org_links": links}


def _org_pages_from_careers(db: Session) -> int:
    """The LinkedIn page of an organization whose website links none, from its person's work history."""
    have = set(db.scalars(select(MedtechLink.org_id).where(MedtechLink.platform == "linkedin", MedtechLink.org_id.is_not(None))))
    added = 0
    for p in db.scalars(select(MedtechPerson).where(MedtechPerson.org_id.is_not(None), MedtechPerson.profile.is_not(None))).all():
        if p.org_id in have:
            continue
        org = db.get(MedtechOrg, p.org_id)
        mine = _plain(org.name)
        for job in (p.profile or {}).get("experience") or []:
            theirs = _plain(job.get("company") or "")
            if not job.get("company_linkedin") or not theirs or not (mine == theirs or f" {mine} " in f" {theirs} " or f" {theirs} " in f" {mine} "):
                continue
            slug = job["company_linkedin"].rstrip("/").rsplit("/", 1)[-1]
            # A bought company's page often leads to the buyer (Audacious Inquiry -> pointclickcare): an editor decides.
            sure = mine == theirs and (slug.isdigit() or names_match(org.name, slug))
            added += add_link(db, org_id=org.id, platform="linkedin", url=job["company_linkedin"], found_on="linkedin",
                              evidence=f"{p.name}'s work history: {job['company']}", status="ok" if sure else "check")
            have.add(org.id)
            break
    db.commit()
    return added


def _plain(name: str) -> str:
    from app.services.ecosystem import entity_key

    return entity_key(name)


# ---- 4. Other accounts, by web search ------------------------------------------------------------------------------
def _search(query: str) -> list:
    from app.services import websearch

    return websearch._duckduckgo(query, 15)


def _first_names(p: MedtechPerson) -> set[str]:
    """The names they go by: "Jim" in the directory, "James S." on LinkedIn, "Christopher (Chris)"."""
    full = f"{p.name.split()[0]} {((p.profile or {}).get('name') or '').rsplit(' ', 1)[0]}"
    return {w for w in re.findall(r"[a-zà-ÿ]+", full.lower()) if len(w) > 2} or {p.name.split()[0].lower()}


def judge_hit(p: MedtechPerson, org: MedtechOrg | None, hit) -> tuple[str, str, str] | None:
    """(platform, address, status) when a search result is this person's account or biography, else None. The
    result's title must carry their name, and its text something else that is theirs: the organization, a company
    they work at, or the medtech setting. Living in Maryland is not enough: that found a Jim Hughes who is a chef in
    Ocean City. It can still be a namesake, so accounts are "check"."""
    title = _clean(hit.title).lower()
    last = re.sub(r"[^\w\- ]", "", p.name).split()[-1].lower()
    words = set(re.findall(r"[\wà-ÿ\-]+", title))
    if last not in words or not (_first_names(p) & words):
        return None
    social = social_link(hit.url)
    if social:
        if social[0] == "linkedin":
            return None  # the directory gives the right profile
        text = f"{title} {_clean(hit.snippet).lower()}"
        firms = [org.name] if org else []
        firms += [j.get("company") or "" for j in (p.profile or {}).get("current") or []]
        # Not their own name: "Niland Consulting" says nothing about which Bill Niland an account belongs to.
        own = set(re.findall(r"[\wà-ÿ]+", p.name.lower())) | _first_names(p)
        skip = _GENERIC | own | {"consulting", "advisors", "group", "self", "employed", "johns", "county", "greater",
                                 "baltimore", "bethesda", "frederick", "montgomery", "college", "school", "state"}
        near = any(re.search(rf"\b{re.escape(w)}", text) for f in firms for w in re.findall(r"[a-z0-9]+", f.lower()) if len(w) > 3 and w not in skip)
        near = near or bool(re.search(r"\b(med ?tech|medical devices?|biotech|umd|umb|jhu|johns hopkins)\b", text))
        return (*social, "check") if near else None
    if org and org.website and not org.site_is_other:
        mine = re.sub(r"^www\.", "", urlparse(org.website).hostname or "")
        host = re.sub(r"^www\.", "", urlparse(hit.url).hostname or "")
        path = urlparse(hit.url).path.lower()
        page = path.rstrip("/").rsplit("/", 1)[-1]  # "deborah-hemingway", not "…-chosen-for-leadership-maryland-2025"
        if (mine and (host == mine or host.endswith("." + mine)) and last in page and page.count("-") <= 4
                and not re.search(r"/(news|blog|press|20\d\d|events?)/", path)):
            return "bio", hit.url, "ok"
    return None


def find_accounts(db: Session, progress, only: Only | None = None) -> dict:
    todo = _people_todo(db, MedtechPerson.searched_at.is_(None), only)
    added = failures = searched = 0
    for n, p in enumerate(todo, 1):
        progress(f"Searching the web for {p.name}'s other accounts", n - 1, len(todo))
        org = db.get(MedtechOrg, p.org_id) if p.org_id else None
        place = org.name if org else "Maryland medtech"
        try:
            hits = _search(f"{p.name} {place} twitter facebook instagram youtube")
            hits += _search(f"{p.name} {place} bio")
        except Exception as e:  # noqa: BLE001 - tried again on the next Update
            log.info("Search for %s failed: %s", p.name, e)
            failures += 1
            if failures >= 3:
                raise MedtechError(f"The web search asked to slow down after {searched} people. Press Update again later: it "
                                   "carries on where it stopped.") from e
            continue
        failures = 0
        kept: set[str] = set()
        for hit in hits:
            found = judge_hit(p, org, hit)
            if found is None or found[0] in kept:  # the best-ranked result of each kind
                continue
            kept.add(found[0])
            added += add_link(db, person_id=p.id, platform=found[0], url=found[1], found_on="search",
                              evidence=f"{_clean(hit.title)} — {_clean(hit.snippet)[:300]}", status=found[2])
        p.searched_at = utcnow()
        searched += 1
        db.commit()
    return {"searched": searched, "people_links": added}


# ---- Running it ---------------------------------------------------------------------------------------------------
STEPS = (("directory", "Reading the Who's Who page"), ("profiles", "Reading LinkedIn profiles"),
         ("sites", "Reading organization websites"), ("accounts", "Searching for other accounts"))


def _put(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
        flag_modified(row, "value")


def _state(db: Session) -> dict:
    row = db.get(AppSetting, STATE_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {"running": False}


def _patch(db: Session, **patch) -> None:
    _put(db, STATE_KEY, {**_state(db), **patch})
    db.commit()


def status(db: Session) -> dict:
    state = _state(db)
    if state.get("running") and not _lock.locked():
        state.update(running=False, error=state.get("error") or "Stopped when the server restarted. Press Update to carry on.")
    profiles = len(_need_profile(db))
    state["waiting"] = {
        "profiles": profiles,
        "sites": len(_orgs_todo(db)),
        "accounts": len(_people_todo(db, MedtechPerson.searched_at.is_(None), None)),
        "cost_usd": round(profiles * PROFILE_USD, 2),
    }
    return state


def collect(db: Session, only: Only | None = None) -> dict:
    """All four steps, or the last three for one person or organization. A step that fails is reported and the next
    ones still run; what is stored stays."""
    result: dict = {}
    errors: list[str] = []

    def progress(step: str, done: int = 0, total: int = 0) -> None:
        _patch(db, step=step, done=done, total=total)

    def directory(db: Session, progress, only: Only | None = None) -> dict:
        return save_directory(db, parse_directory(_get_page(DIRECTORY_URL)[0]))

    for (key, label), step in zip(STEPS, (directory, read_profiles, read_sites, find_accounts)):
        if only and key == "directory":
            continue
        progress(label)
        try:
            result.update(step(db, progress, only))
        except MedtechError as e:
            db.rollback()
            errors.append(str(e))
        except Exception as e:  # noqa: BLE001 - one step never stops the others
            log.exception("Maryland MedTech: %s failed", key)
            db.rollback()
            errors.append(f"{label} didn't finish ({type(e).__name__}). Press Update to try again.")
    _patch(db, running=False, step="Done", done=0, total=0, result=result, errors=errors, finished_at=datetime.now(timezone.utc).isoformat())
    return result


def start(db: Session, only: Only | None = None) -> dict:
    if not _lock.acquire(blocking=False):
        raise MedtechError("An update is already running. Its progress is shown on this page.")
    try:
        _patch(db, running=True, step=STEPS[1 if only else 0][1], done=0, total=0, result=None, errors=[], error=None,
               started_at=datetime.now(timezone.utc).isoformat(), finished_at=None)
        threading.Thread(target=_background, args=(only,), name="medtech-collect", daemon=True).start()
    except Exception:
        db.rollback()
        _lock.release()
        raise
    return status(db)


def _background(only: Only | None = None) -> None:
    try:
        with session_factory() as db:
            collect(db, only)
    except Exception as e:  # noqa: BLE001 - the progress panel must always end
        log.exception("Maryland MedTech update failed")
        with session_factory() as db:
            _patch(db, running=False, step="Stopped", error=f"Something went wrong ({type(e).__name__}). Press Update to try again.",
                   finished_at=datetime.now(timezone.utc).isoformat())
    finally:
        _lock.release()


# ---- Reading and editing ------------------------------------------------------------------------------------------
_ORDER = {p: i for i, p in enumerate(PLATFORMS)}


def _link_out(link: MedtechLink) -> dict:
    return {"id": link.id, "platform": link.platform, "url": link.url, "found_on": link.found_on, "evidence": link.evidence, "status": link.status}


def _links(db: Session) -> tuple[dict[int, list[dict]], dict[int, list[dict]]]:
    people: dict[int, list[dict]] = {}
    orgs: dict[int, list[dict]] = {}
    rows = db.scalars(select(MedtechLink).where(MedtechLink.status != "removed")).all()
    for link in sorted(rows, key=lambda x: (_ORDER.get(x.platform, 99), x.status != "ok", x.id)):
        (people.setdefault(link.person_id, []) if link.person_id else orgs.setdefault(link.org_id, [])).append(_link_out(link))
    return people, orgs


def _person_out(p: MedtechPerson, links: list[dict]) -> dict:
    current = (p.profile or {}).get("current") or []
    return {"id": p.id, "name": p.name, "credentials": p.credentials, "section": p.section, "role": p.role, "known_for": p.known_for,
            "photo": f"/api/uploads/{p.photo_id}" if p.photo_id else None, "org_id": p.org_id, "listed": p.listed, "headline": p.headline,
            "location": p.location, "followers": p.followers, "current": [{k: j.get(k) for k in ("title", "company", "company_linkedin", "start")} for j in current],
            "profile_read_at": p.profile_read_at, "profile_error": p.profile_error, "added_by": p.added_by, "links": links}


def _org_out(o: MedtechOrg, links: list[dict]) -> dict:
    return {"id": o.id, "name": o.name, "website": o.website, "site_name": o.site_name, "site_is_other": o.site_is_other,
            "description": o.description, "logo_url": o.logo_url, "site_read_at": o.site_read_at, "site_error": o.site_error, "added_by": o.added_by, "links": links}


def overview(db: Session) -> dict:
    """Everything the page lists (78 people: small enough to filter in the browser)."""
    people_links, org_links = _links(db)
    return {
        "source_url": DIRECTORY_URL,
        "sections": sections(db),
        "people": [_person_out(p, people_links.get(p.id, [])) for p in db.scalars(select(MedtechPerson).where(MedtechPerson.hidden.is_(False)).order_by(MedtechPerson.position, MedtechPerson.id))],
        "orgs": [_org_out(o, org_links.get(o.id, [])) for o in db.scalars(select(MedtechOrg).where(MedtechOrg.hidden.is_(False)).order_by(func.lower(MedtechOrg.name)))],
        "status": status(db),
    }


def person_detail(db: Session, person_id: int) -> dict:
    p = _person(db, person_id)
    links = [_link_out(x) for x in db.scalars(select(MedtechLink).where(MedtechLink.person_id == p.id, MedtechLink.status != "removed"))]
    return {**_person_out(p, sorted(links, key=lambda x: _ORDER.get(x["platform"], 99))), "about": p.about, "profile": p.profile}


def new_link(db: Session, url: str, person_id: int | None = None, org_id: int | None = None, kind: str = "website") -> dict:
    """An editor adds a page by its address. Social pages are recognized; any other address is what the editor says it
    is: a website, or a news page or feed (those two are read for news)."""
    if bool(person_id) == bool(org_id):
        raise MedtechError("Choose one person or one organization to add the link to.")
    if db.get(MedtechPerson if person_id else MedtechOrg, person_id or org_id) is None:
        raise MedtechError("That person or organization is no longer in the list.")
    url = url.strip()
    if not re.match(r"https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if not parsed.hostname or "." not in parsed.hostname:
        raise MedtechError("That doesn't look like a web address. Paste the full address, for example https://x.com/name.")
    platform, clean = social_link(url) or (kind, url)
    q = select(MedtechLink).where(func.lower(MedtechLink.url) == clean.lower(),
                                  MedtechLink.person_id == person_id if person_id else MedtechLink.org_id == org_id)
    link = db.scalar(q)
    if link is not None and link.status == "ok":
        raise MedtechError("That link is already in the list.")
    if link is None:
        link = MedtechLink(person_id=person_id, org_id=org_id, platform=platform, url=clean[:1000], found_on="editor")
        db.add(link)
    link.status, link.found_on, link.platform = "ok", "editor", platform
    db.commit()
    return _link_out(link)


def edit_link(db: Session, link_id: int, url: str, kind: str = "website") -> dict:
    """An editor corrects a link. The old address stays as a removed link, so an update can't bring it back."""
    link = db.get(MedtechLink, link_id)
    if link is None or link.status == "removed":
        raise MedtechError("That link is no longer in the list.")
    link.status = "removed"  # not saved yet: new_link saves both together, or neither
    try:
        return new_link(db, url, link.person_id, link.org_id, kind)
    except MedtechError:
        db.rollback()
        raise


def set_link(db: Session, link_id: int, status_: str) -> dict:
    link = db.get(MedtechLink, link_id)
    if link is None:
        raise MedtechError("That link is no longer in the list.")
    link.status = status_
    db.commit()
    return _link_out(link)


# ---- Editors add, change and remove people and organizations ---------------------------------------------------------
def sections(db: Session) -> list[dict]:
    row = db.get(AppSetting, SECTIONS_KEY)
    return list(row.value) if row is not None and isinstance(row.value, list) else []


def _person(db: Session, person_id: int) -> MedtechPerson:
    p = db.get(MedtechPerson, person_id)
    if p is None or p.hidden:
        raise MedtechError("That person is no longer in the list.")
    return p


def _org(db: Session, org_id: int) -> MedtechOrg:
    o = db.get(MedtechOrg, org_id)
    if o is None or o.hidden:
        raise MedtechError("That organization is no longer in the list.")
    return o


def _website(url: str | None) -> str | None:
    url = (url or "").strip()
    if not url:
        return None
    if not re.match(r"https?://", url, re.I):
        url = "https://" + url
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        host = ""
    if "." not in host or " " in url:
        raise MedtechError("That website address doesn't look right. Use the full address, for example https://company.com.")
    if social_link(url):
        raise MedtechError("That is a social page, not a website. Leave the website empty and add the page under Links after saving.")
    return url[:1000]


def _mark(row, fields) -> None:
    row.edited = sorted({*(row.edited or []), *fields})


def _section(db: Session, key: str | None, new: str | None) -> str:
    """The section picked, or a new one the editor named."""
    have = sections(db)
    title = _clean(new)[:120]
    if title:
        same = next((s for s in have if s["title"].lower() == title.lower()), None)
        if same:
            return same["key"]
        made = "own-" + (re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or uuid.uuid4().hex[:8])
        _put(db, SECTIONS_KEY, [*have, {"key": made, "title": title, "note": None, "own": True}])
        return made
    if key and any(s["key"] == key for s in have):
        return key
    raise MedtechError("Choose a section, or name a new one.")


def add_org(db: Session, name: str, website: str | None = None, description: str | None = None, commit: bool = True) -> MedtechOrg:
    name, website = _clean(name)[:300], _website(website)
    if not name:
        raise MedtechError("Give the organization's name.")
    key = org_key(name, website)
    org = db.scalar(select(MedtechOrg).where(MedtechOrg.key == key))
    if org is None and not website:  # the same name without an address is the one already there
        org = db.scalar(select(MedtechOrg).where(func.lower(MedtechOrg.name) == name.lower(), MedtechOrg.hidden.is_(False)))
    if org is not None and not org.hidden:
        raise MedtechError(f"{org.name} is already in the list.")
    if org is None:
        org = MedtechOrg(key=key, name=name, website=website, added_by="editor")
        db.add(org)
    org.hidden, org.name = False, name  # one removed earlier comes back with what was known about it
    if _clean(description):
        org.description = (description or "").strip()[:2000]
        _mark(org, ["description"])
    db.flush()
    if commit:
        db.commit()
    return org


def edit_org(db: Session, org_id: int, changes: dict) -> MedtechOrg:
    org = _org(db, org_id)
    if "name" in changes:
        if not _clean(changes["name"]):
            raise MedtechError("Give the organization's name.")
        org.name = _clean(changes["name"])[:300]
    if "website" in changes and (site := _website(changes["website"])) != org.website:
        org.website, org.site_read_at, org.site_error, org.site_name, org.site_is_other = site, None, None, None, False
    if "description" in changes:
        org.description = (changes["description"] or "").strip()[:2000] or None
    _mark(org, changes)
    db.commit()
    return org


def remove_org(db: Session, org_id: int) -> None:
    org = _org(db, org_id)
    names = db.scalars(select(MedtechPerson.name).where(MedtechPerson.org_id == org.id, MedtechPerson.hidden.is_(False))).all()
    if names:
        raise MedtechError(f"{', '.join(names[:3])}{' and others' if len(names) > 3 else ''} still belong{'s' if len(names) == 1 else ''} to "
                           f"{org.name}. Give them another organization or remove them first.")
    org.hidden = True
    db.commit()


def _photo_id(db: Session, photo_id: str | None) -> str | None:
    if photo_id and db.get(Upload, photo_id) is None:
        raise MedtechError("The photo didn't arrive. Choose it again.")
    return photo_id or None


def add_person(db: Session, data: dict) -> MedtechPerson:
    """data: name, role, known_for, section or new_section, org_id or new_org + new_org_website, linkedin, photo_id."""
    name, creds = split_name(data.get("name") or "")
    key = person_key(name)
    if not key:
        raise MedtechError("Give the person's name.")
    linkedin = None
    if (data.get("linkedin") or "").strip():
        raw = data["linkedin"].strip()
        found = social_link(raw if re.match(r"https?://", raw, re.I) else "https://" + raw)
        if not found or "linkedin.com/in/" not in found[1]:
            raise MedtechError("That isn't a person's LinkedIn profile. The address looks like https://www.linkedin.com/in/name.")
        linkedin = found[1]
        owner = db.scalar(select(MedtechPerson).join(MedtechLink, MedtechLink.person_id == MedtechPerson.id).where(
            func.lower(MedtechLink.url) == linkedin.lower(), MedtechLink.status != "removed", MedtechPerson.hidden.is_(False)))
        if owner is not None:
            raise MedtechError(f"{owner.name} is already in the list with that LinkedIn profile.")
    p = db.scalar(select(MedtechPerson).where(MedtechPerson.key == key))
    if p is not None and not p.hidden:
        raise MedtechError(f"{p.name} is already in the list.")
    section = _section(db, data.get("section"), data.get("new_section"))
    if _clean(data.get("new_org")):
        org_id = add_org(db, data["new_org"], data.get("new_org_website"), commit=False).id
    else:
        org_id = _org(db, data["org_id"]).id if data.get("org_id") else None
    if p is None:
        last = db.scalar(select(func.max(MedtechPerson.position))) or 0
        p = MedtechPerson(key=key, name=name, section=section, position=last + 1, added_by="editor")
        db.add(p)
    p.hidden, p.listed, p.name, p.credentials, p.section, p.org_id = False, True, name[:300], (creds or "")[:100] or None, section, org_id
    p.role, p.known_for = _clean(data.get("role")) or None, _clean(data.get("known_for")) or None
    p.photo_id = _photo_id(db, data.get("photo_id")) or p.photo_id
    _mark(p, ["name", "credentials", "section", "org_id", "role", "known_for", *(["photo_id"] if data.get("photo_id") else [])])
    db.flush()
    if linkedin:
        add_link(db, person_id=p.id, platform="linkedin", url=linkedin, found_on="editor")
        link = db.scalar(select(MedtechLink).where(MedtechLink.person_id == p.id, func.lower(MedtechLink.url) == linkedin.lower()))
        link.status = "ok"
    db.commit()
    return p


def edit_person(db: Session, person_id: int, changes: dict) -> MedtechPerson:
    p = _person(db, person_id)
    done = []
    if "name" in changes:
        name, creds = split_name(changes["name"] or "")
        if not person_key(name):
            raise MedtechError("Give the person's name.")
        p.name, p.credentials = name[:300], (creds or "")[:100] or None  # the key stays: the directory still finds them
        done += ["name", "credentials"]
    for field in ("role", "known_for"):
        if field in changes:
            setattr(p, field, _clean(changes[field]) or None)
            done.append(field)
    if changes.get("section") or changes.get("new_section"):
        p.section = _section(db, changes.get("section"), changes.get("new_section"))
        done.append("section")
    if _clean(changes.get("new_org")):
        p.org_id = add_org(db, changes["new_org"], changes.get("new_org_website"), commit=False).id
        done.append("org_id")
    elif "org_id" in changes:
        p.org_id = _org(db, changes["org_id"]).id if changes["org_id"] else None
        done.append("org_id")
    if changes.get("photo_id"):
        p.photo_id = _photo_id(db, changes["photo_id"])
        done.append("photo_id")
    _mark(p, done)
    db.commit()
    return p


def remove_person(db: Session, person_id: int) -> None:
    _person(db, person_id).hidden = True
    db.commit()


def read_one(db: Session, person_id: int | None = None, org_id: int | None = None) -> dict:
    """Read one person (profile, their organization's site when it wasn't read yet, other accounts) or one organization."""
    if person_id:
        p = _person(db, person_id)
        org = db.get(MedtechOrg, p.org_id) if p.org_id else None
        return start(db, Only(person_id=p.id, org_id=org.id if org and not org.site_read_at else None))
    org = _org(db, org_id or 0)
    if not org.website:
        raise MedtechError("This organization has no website yet. Add one with Edit, then read it.")
    return start(db, Only(org_id=org.id))
