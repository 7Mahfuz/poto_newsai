"""Copyright-safe image candidates for a generated article.

Sources:
- People: a public figure's own portrait. Wikidata finds the person by full name; a member of Congress gets the
  official portrait (U.S. government work, public domain, via the unitedstates/images project), and anyone with
  a photo on Wikidata gets that Wikimedia Commons file with its licence.
- Places, objects, settings: Pexels and Unsplash (free API keys, credit required), Openverse (no key; only
  pictures whose licence allows commercial use and changes) and Wikimedia Commons (only freely-licensed files).
- The outlets' own photos, credited to the outlet (safe=False): a new draft shows one by default, and the editor
  must confirm the newsroom has rights to it before approving (editorial.IMAGE_RIGHTS).

Wikimedia asks bots to say who they are: the User-Agent names the app and, when BOT_CONTACT is set, a contact.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)
_TAG = re.compile(r"<[^>]+>")
FREE_LICENSES = ("cc0", "public domain", "cc by", "cc-by", "pd-")
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
# Official portraits of members of Congress (from GPO, public domain), keyed by Bioguide ID.
CONGRESS_PHOTO = "https://raw.githubusercontent.com/unitedstates/images/gh-pages/congress/{size}/{bioguide}.jpg"
CONGRESS_LIST = "https://raw.githubusercontent.com/unitedstates/congress-legislators/gh-pages/legislators-current.json"
CONGRESS_TTL = 24 * 3600
MAX_FREE = 8  # free photos kept per search (portraits come on top)
MAX_PORTRAITS = 4
STOCK = ("pexels", "unsplash")  # model-released stock photos: generic scenes, never a named person


def wikimedia_ready() -> bool:
    """Wikimedia refuses bots without a contact in the User-Agent: Commons and Wikidata need BOT_CONTACT."""
    return bool(get_settings().bot_contact)


def user_agent() -> str:
    s = get_settings()
    contact = getattr(s, "bot_contact", "")
    return f"NewsAI-Prototype/0.1 ({contact}) httpx" if contact else "NewsAI-Prototype/0.1 (news image credits) httpx"


def no_derivatives(license: str | None) -> bool:
    """The licence forbids changed versions (CC BY-ND): no text may be added to the picture."""
    lic = (license or "").lower()
    return bool(re.search(r"(^|[^a-z])nd([^a-z]|$)", lic) or "noderiv" in lic.replace(" ", "").replace("-", ""))


def share_alike(license: str | None) -> bool:
    """Changed versions must keep the same licence (CC BY-SA)."""
    lic = (license or "").lower()
    return bool(re.search(r"(^|[^a-z])sa([^a-z]|$)", lic) or "share" in lic)


# ---- Stock libraries ----------------------------------------------------------------------------------------


def _pexels(http: httpx.Client, q: str, key: str) -> list[dict]:
    r = http.get("https://api.pexels.com/v1/search", params={"query": q, "per_page": 3}, headers={"Authorization": key})
    r.raise_for_status()
    return [
        {
            "url": p["src"]["large"],
            "thumb": p["src"]["medium"],
            "credit": f"Photo by {p['photographer']} on Pexels",
            "link": p["url"],
            "provider": "pexels",
            "license": "Pexels License",
            "safe": True,
        }
        for p in r.json().get("photos", [])
    ]


def _unsplash(http: httpx.Client, q: str, key: str) -> list[dict]:
    r = http.get(
        "https://api.unsplash.com/search/photos",
        params={"query": q, "per_page": 3, "orientation": "landscape"},
        headers={"Authorization": f"Client-ID {key}"},
    )
    r.raise_for_status()
    return [
        {
            "url": p["urls"]["regular"],
            "thumb": p["urls"]["small"],
            "credit": f"Photo by {p['user']['name']} on Unsplash",
            "link": p["links"]["html"],
            "provider": "unsplash",
            "license": "Unsplash License",
            "safe": True,
        }
        for p in r.json().get("results", [])
    ]


def _openverse_license(lic: str, version: str | None) -> str:
    if lic == "cc0":
        return "CC0"
    if lic == "pdm":
        return "Public domain"
    return f"CC {lic.upper()} {version or ''}".strip()


def _openverse(http: httpx.Client, q: str) -> list[dict]:
    """Openverse (WordPress): 800M+ openly licensed pictures from Flickr, museums, Commons… No key needed. Only
    licences that allow commercial use and changes (CC0, public domain, CC BY, CC BY-SA)."""
    r = http.get(
        "https://api.openverse.org/v1/images/",
        params={"q": q, "license_type": "commercial,modification", "page_size": 4, "mature": "false"},
    )
    r.raise_for_status()
    out = []
    for p in r.json().get("results", []):
        if not p.get("url"):
            continue
        lic = _openverse_license(p.get("license") or "", p.get("license_version"))
        source = (p.get("source") or p.get("provider") or "Openverse").replace("_", " ").title()
        out.append(
            {
                "url": p["url"],
                "thumb": p.get("thumbnail") or p["url"],
                "credit": f"{(p.get('creator') or 'Unknown').strip()} / {source} ({lic})"[:300],
                "link": p.get("foreign_landing_url") or p["url"],
                "provider": "openverse",
                "license": lic,
                "safe": True,
            }
        )
    return out


def _commons_candidate(page: dict) -> dict | None:
    """A Commons file page (with imageinfo + extmetadata) as a candidate, or None when it isn't freely licensed."""
    info = (page.get("imageinfo") or [{}])[0]
    meta = info.get("extmetadata") or {}
    lic = (meta.get("LicenseShortName", {}).get("value") or "").strip()
    if not lic or not any(f in lic.lower() for f in FREE_LICENSES):
        return None
    url = info.get("thumburl") or info.get("url")
    if not url:
        return None
    artist = _TAG.sub("", meta.get("Artist", {}).get("value") or "Unknown").strip() or "Unknown"
    return {
        "url": url,
        "thumb": url,
        "credit": f"{artist} / Wikimedia Commons ({lic})"[:300],
        "link": info.get("descriptionurl"),
        "provider": "wikimedia",
        "license": lic,
        "safe": True,
    }


_IMAGEINFO = {"prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1200,
              "iiextmetadatafilter": "LicenseShortName|Artist"}


def _wikimedia(http: httpx.Client, q: str) -> list[dict]:
    r = http.get(
        COMMONS_API,
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"{q} filetype:bitmap",
            "gsrnamespace": 6,
            "gsrlimit": 4,
            **_IMAGEINFO,
        },
    )
    r.raise_for_status()
    pages = sorted((r.json().get("query", {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    return [c for c in map(_commons_candidate, pages) if c]


# ---- People -------------------------------------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _values(claims: dict, prop: str) -> list:
    out = []
    for c in claims.get(prop) or []:
        v = (c.get("mainsnak") or {}).get("datavalue", {}).get("value")
        if isinstance(v, dict):
            v = v.get("id")
        if v:
            out.append(v)
    return out


def _find_people(http: httpx.Client, name: str, limit: int = 2) -> list[dict]:
    """People on Wikidata whose name (or another name they go by) is exactly `name`, most relevant first."""
    if len(_norm(name).split()) < 2:  # a full name: "Moore" alone would match strangers
        return []
    r = http.get(WIKIDATA_API, params={"action": "wbsearchentities", "search": name, "language": "en",
                                       "uselang": "en", "type": "item", "limit": 7, "format": "json"})
    r.raise_for_status()
    hits = [h["id"] for h in r.json().get("search", []) if _norm((h.get("match") or {}).get("text", "")) == _norm(name)]
    if not hits:
        return []
    r = http.get(WIKIDATA_API, params={"action": "wbgetentities", "ids": "|".join(hits), "languages": "en",
                                       "props": "claims|labels|descriptions", "format": "json"})
    r.raise_for_status()
    entities = r.json().get("entities") or {}
    people = []
    for qid in hits:
        e = entities.get(qid) or {}
        claims = e.get("claims") or {}
        if "Q5" not in _values(claims, "P31"):  # instance of: human
            continue
        bioguide, files = _values(claims, "P1157")[:1], _values(claims, "P18")[:2]
        if not (bioguide or files):
            continue
        people.append({
            "qid": qid,
            "name": (e.get("labels", {}).get("en") or {}).get("value") or name,
            "about": (e.get("descriptions", {}).get("en") or {}).get("value") or "",
            "bioguide": bioguide[0] if bioguide else None,
            "files": files,
        })
        if len(people) >= limit:
            break
    return people


_congress: dict = {"at": 0.0, "by_name": {}}
_congress_lock = threading.Lock()


def _congress_members(http: httpx.Client) -> dict[str, dict]:
    """Current members of Congress by normalized name (official name, first + last, nickname + last). The list
    (open data, ~1.5 MB) is kept for a day."""
    with _congress_lock:
        if _congress["by_name"] and time.time() - _congress["at"] < CONGRESS_TTL:
            return _congress["by_name"]
        r = http.get(CONGRESS_LIST)
        r.raise_for_status()
        by_name: dict[str, dict] = {}
        for m in r.json():
            bioguide, n = (m.get("id") or {}).get("bioguide"), m.get("name") or {}
            term = (m.get("terms") or [{}])[-1]
            if not bioguide:
                continue
            if term.get("type") == "sen":
                about = f"U.S. Senator from {term.get('state', '')}"
            else:
                district = term.get("district")
                about = f"U.S. Representative from {term.get('state', '')}" + (f"-{district}" if district else "")
            if term.get("party"):
                about += f" ({term['party']})"
            member = {"bioguide": bioguide, "name": n.get("official_full") or f"{n.get('first', '')} {n.get('last', '')}",
                      "about": about}
            for full in (n.get("official_full"), f"{n.get('first', '')} {n.get('last', '')}",
                         f"{n.get('nickname', '')} {n.get('last', '')}" if n.get("nickname") else None):
                if full and _norm(full):
                    by_name.setdefault(_norm(full), member)
        _congress.update(at=time.time(), by_name=by_name)
        return by_name


def _congress_portrait(http: httpx.Client, member: dict) -> dict | None:
    url = CONGRESS_PHOTO.format(size="450x550", bioguide=member["bioguide"])
    if http.head(url).status_code != 200:  # a few new members have no GPO photo yet
        return None
    return {
        "url": url,
        "thumb": CONGRESS_PHOTO.format(size="225x275", bioguide=member["bioguide"]),
        "credit": "Official portrait / U.S. Government Publishing Office (public domain)",
        "link": f"https://bioguide.congress.gov/search/bio/{member['bioguide']}",
        "provider": "congress",
        "license": "Public domain (U.S. government work)",
        "safe": True,
        "person": member["name"],
        "person_about": member["about"],
    }


def _portraits(http: httpx.Client, name: str, wikimedia: bool) -> list[dict]:
    """Free portraits of the public figure called `name`: a member of Congress's official portrait (no setup
    needed), then the person's photos on Wikidata (needs BOT_CONTACT, Wikimedia's rule for bots)."""
    out: list[dict] = []
    done: set[str] = set()  # Bioguide IDs already shown
    try:
        member = _congress_members(http).get(_norm(name))
        if member:
            c = _congress_portrait(http, member)
            if c:
                out.append(c)
                done.add(member["bioguide"])
    except (httpx.HTTPError, ValueError) as e:
        log.info("Congress portrait lookup failed for %r: %s", name, e)
    if not wikimedia:
        return out
    for person in _find_people(http, name):
        who = {"person": person["name"], "person_about": person["about"][:200]}
        if person["bioguide"] and person["bioguide"] not in done:
            c = _congress_portrait(http, {"bioguide": person["bioguide"], "name": person["name"], "about": person["about"]})
            if c:
                out.append(c)
                done.add(person["bioguide"])
        if person["files"]:
            r = http.get(COMMONS_API, params={"action": "query", "format": "json",
                                              "titles": "|".join(f"File:{f}" for f in person["files"]), **_IMAGEINFO})
            r.raise_for_status()
            pages = (r.json().get("query", {}).get("pages") or {}).values()
            by_title = {p.get("title", "").removeprefix("File:"): p for p in pages}
            for f in person["files"]:  # Wikidata's order: its preferred photo first
                c = _commons_candidate(by_title.get(f) or {})
                if c:
                    out.append({**c, **who})
    return out


# ---- Search -------------------------------------------------------------------------------------------------


def source_candidate(url: str, outlet: str | None, link: str | None) -> dict:
    """An outlet's own photo, credited to the outlet. Rights unknown until the editor confirms them."""
    # A post's source is named "TEDCO on LinkedIn": the caption readers see says only whose photo it is.
    name = re.sub(r"\s+on (LinkedIn|Facebook|Instagram)$", "", (outlet or "").strip(), flags=re.I) or _host(url)
    return {
        "url": url,
        "thumb": url,
        "credit": f"Photo: {name}"[:300],
        "outlet": name,
        "link": link or url,
        "provider": "source",
        "license": "Rights not confirmed",
        "safe": False,
    }


def _host(url: str) -> str:
    m = re.match(r"https?://(?:www\.)?([^/:?#]+)", url or "")
    return m.group(1) if m else "the source outlet"


def find_candidates(queries: list[str], reference_images: list, people: list[str] | tuple = ()) -> list[dict]:
    """Portraits of `people` (public figures, by full name), free-licensed photos for `queries`, then the outlets'
    own photos. All lookups run at once; results keep this order.

    `reference_images`: (image url, outlet name, article url) tuples, or bare image urls."""
    s = get_settings()
    wikimedia = bool(getattr(s, "bot_contact", ""))
    tasks: list[tuple[str, str, object]] = []
    for name in dict.fromkeys(p.strip() for p in people if p and p.strip()):
        tasks.append(("portrait", name, wikimedia))
        if len(tasks) >= 3:
            break
    for q in queries[:3]:
        for prov, key in (("pexels", s.pexels_api_key), ("unsplash", s.unsplash_access_key),
                          ("openverse", True), ("wikimedia", wikimedia)):
            if key:
                tasks.append((prov, q, key))

    with httpx.Client(timeout=15, headers={"User-Agent": user_agent()}, follow_redirects=True) as http:
        def run(task: tuple[str, str, object]) -> list[dict]:
            prov, q, key = task
            try:
                if prov == "portrait":
                    return _portraits(http, q, bool(key))
                if prov == "pexels":
                    return _pexels(http, q, key)
                if prov == "unsplash":
                    return _unsplash(http, q, key)
                if prov == "openverse":
                    return _openverse(http, q)
                return _wikimedia(http, q)
            except Exception as e:  # noqa: BLE001 - one library failing must not lose the others
                log.info("image search %s failed for %r: %s", prov, q, e)
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(run, tasks))

    portraits = [c for (prov, _, _), found in zip(tasks, results) if prov == "portrait" for c in found]
    # A search that turned out to be a person's name: stock libraries answer it with strangers' faces, which must
    # never pass for that person. Openverse and Commons match the name in titles and captions, so they stay.
    is_person = {_norm(q) for (prov, q, _), found in zip(tasks, results) if prov == "portrait" and found}
    lists = [
        found for (prov, q, _), found in zip(tasks, results)
        if prov != "portrait" and not (prov in STOCK and _norm(q) in is_person)
    ]
    # Take turns between the libraries, so the cut below leaves some of each rather than only the first ones.
    free = [c for row in zip_longest(*lists) for c in row if c]
    for c in free:
        c["stock"] = True  # found by keywords: shows nothing of the story itself
    seen: set[str] = set()

    def keep(cands: list[dict], n: int) -> list[dict]:
        out = []
        for c in cands:
            if c.get("url") and c["url"] not in seen and len(out) < n:
                seen.add(c["url"])
                out.append(c)
        return out

    unique = keep(portraits, MAX_PORTRAITS) + keep(free, MAX_FREE)  # room left for the outlets' photos
    for ref in reference_images[:4]:
        url, outlet, link = (ref, None, None) if isinstance(ref, str) else ref
        if url and url not in seen:
            seen.add(url)
            unique.append(source_candidate(url, outlet, link))
    return unique
