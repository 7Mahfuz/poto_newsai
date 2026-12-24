"""An organization's own pictures: its logo (for the Potomac24 news card) and the main photo of its website.

The logo comes from its LinkedIn or Facebook page when a post brought one (square and sharp), else from its
website: the logo it declares for search engines (JSON-LD), its app icon, or an <img> named "logo". The photo is
the website's share picture (og:image). Website answers are kept for a week per organization, so a draft never
waits on the same site twice. Sites that ask programs not to read them are left alone (polite_get).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urljoin

from sqlalchemy.orm import Session

from app.models import AppSetting

log = logging.getLogger(__name__)

CACHE_KEY = "org_images"
TTL = timedelta(days=7)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_IMG = re.compile(r"<img\b[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z:-]+)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)')
_LD = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.I | re.S)


def _attrs(tag: str) -> dict[str, str]:
    return {k.lower(): unescape(v.strip("\"'")) for k, v in _ATTR.findall(tag)}


def _usable(url: str | None) -> bool:
    """Pictures PIL can draw (no SVG) and not a tracking pixel."""
    if not url or not url.startswith("http"):
        return False
    low = url.lower().split("?")[0]
    return not low.endswith((".svg", ".gif", ".ico")) and "pixel" not in low


def _ld_logo(html: str) -> str | None:
    for block in _LD.findall(html):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                logo = node.get("logo")
                if isinstance(logo, str):
                    return logo
                if isinstance(logo, dict) and isinstance(logo.get("url") or logo.get("contentUrl"), str):
                    return logo.get("url") or logo.get("contentUrl")
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return None


def parse(html: str, base: str) -> dict:
    """{"logo", "photo"} found in a home page, as absolute addresses (None when missing)."""
    photo = None
    for tag in _META.findall(html):
        a = _attrs(tag)
        if (a.get("property") or a.get("name") or "").lower() in ("og:image", "og:image:url", "twitter:image") and a.get("content"):
            photo = photo or urljoin(base, a["content"])
    logos: list[str] = []
    ld = _ld_logo(html)
    if ld:
        logos.append(urljoin(base, ld))
    icons: list[tuple[int, str]] = []
    for tag in _LINK.findall(html):
        a = _attrs(tag)
        rel = (a.get("rel") or "").lower()
        if a.get("href") and ("apple-touch-icon" in rel or rel in ("icon", "shortcut icon")):
            size = max((int(n) for n in re.findall(r"(\d+)x\d+", a.get("sizes") or "")), default=180 if "apple" in rel else 32)
            icons.append((size, urljoin(base, a["href"])))
    for tag in _IMG.findall(html):
        a = _attrs(tag)
        src = a.get("src") or a.get("data-src") or ""
        if src and "logo" in f"{a.get('class', '')} {a.get('alt', '')} {a.get('id', '')} {src}".lower():
            logos.append(urljoin(base, src))
            break
    logos += [u for size, u in sorted(icons, reverse=True) if size >= 96]
    return {"logo": next((u for u in logos if _usable(u)), None), "photo": photo if _usable(photo) else None}


def _read_site(website: str) -> dict:
    from app.services.fetch.http import Blocked, client, polite_get

    try:
        with client() as http:
            r = polite_get(http, website)
    except Blocked:
        return {"logo": None, "photo": None, "note": "The site asks programs not to read it."}
    except Exception as e:  # noqa: BLE001 - no pictures is fine
        return {"logo": None, "photo": None, "note": f"Couldn't open it ({type(e).__name__})."}
    if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
        return {"logo": None, "photo": None, "note": f"The site answered HTTP {r.status_code}."}
    return parse(r.text[:600_000], str(r.url))


def _cache(db: Session) -> dict:
    row = db.get(AppSetting, CACHE_KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def logos(db: Session) -> dict[str, str]:
    """{organization id: logo address} for the logos already known. Reads no website."""
    known = {k: (v or {}).get("logo") or (v or {}).get("site_logo") for k, v in _cache(db).items()}
    return {k: v for k, v in known.items() if v}


def _save(db: Session, cache: dict) -> None:
    row = db.get(AppSetting, CACHE_KEY)
    if row is None:
        db.add(AppSetting(key=CACHE_KEY, value=cache))
    else:
        row.value = cache
    db.flush()  # the next lookup in the same request finds it


def remember_logo(db: Session, org_id: str | None, logo_url: str | None, where: str) -> None:
    """A logo seen beside the organization's post (LinkedIn or Facebook) is the best one: keep it."""
    if not org_id or not _usable(logo_url):
        return
    cache = _cache(db)
    entry = dict(cache.get(org_id) or {})
    if entry.get("logo") == logo_url:
        return
    entry.update(logo=logo_url, logo_from=where)
    cache[org_id] = entry
    _save(db, cache)


def lookup(db: Session, org_id: str | None, website: str | None) -> dict:
    """{"logo", "photo"} for the organization (each may be None). Reads its website at most once a week."""
    if not org_id:
        return {"logo": None, "photo": None}
    cache = _cache(db)
    entry = dict(cache.get(org_id) or {})
    checked = entry.get("site_checked_at")
    fresh = checked and datetime.now(timezone.utc) - datetime.fromisoformat(checked) < TTL
    if website and website.startswith("http") and not fresh:
        found = _read_site(website)
        entry.update(site_logo=found.get("logo"), photo=found.get("photo"), site_note=found.get("note"),
                     site_checked_at=datetime.now(timezone.utc).isoformat())
        cache[org_id] = entry
        _save(db, cache)
    return {"logo": entry.get("logo") or entry.get("site_logo"), "photo": entry.get("photo")}
