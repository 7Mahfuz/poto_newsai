"""Copyright-safe image candidates for a generated article.

Sources (in order): Pexels and Unsplash (free API keys, credit required) and Wikimedia Commons
(no key, but BOT_CONTACT must be set per its robot policy; only freely-licensed files are kept). The outlets' own
photos are included too, credited to the outlet (safe=False): a new draft shows one by default, and the editor
must confirm the newsroom has rights to it before approving (editorial.IMAGE_RIGHTS).
"""

from __future__ import annotations

import logging
import re

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)
_TAG = re.compile(r"<[^>]+>")
FREE_LICENSES = ("cc0", "public domain", "cc by", "cc-by", "pd-")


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


def _wikimedia(http: httpx.Client, q: str) -> list[dict]:
    r = http.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"{q} filetype:bitmap",
            "gsrnamespace": 6,
            "gsrlimit": 4,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": 1200,
        },
    )
    r.raise_for_status()
    out = []
    for page in (r.json().get("query", {}).get("pages") or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName", {}).get("value") or "").strip()
        if not lic or not any(f in lic.lower() for f in FREE_LICENSES):
            continue
        artist = _TAG.sub("", meta.get("Artist", {}).get("value") or "Unknown").strip()
        out.append(
            {
                "url": info.get("thumburl") or info.get("url"),
                "thumb": info.get("thumburl") or info.get("url"),
                "credit": f"{artist} / Wikimedia Commons ({lic})",
                "link": info.get("descriptionurl"),
                "provider": "wikimedia",
                "license": lic,
                "safe": True,
            }
        )
    return out


def any_provider() -> bool:
    s = get_settings()
    return bool(s.pexels_api_key or s.unsplash_access_key or s.bot_contact)


def source_candidate(url: str, outlet: str | None, link: str | None) -> dict:
    """An outlet's own photo, credited to the outlet. Rights unknown until the editor confirms them."""
    name = (outlet or "").strip() or _host(url)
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


def find_candidates(queries: list[str], reference_images: list) -> list[dict]:
    """Free-licensed photos for `queries`, then the outlets' own photos.

    `reference_images`: (image url, outlet name, article url) tuples, or bare image urls."""
    s = get_settings()
    found: list[dict] = []
    ua = f"NewsAI-Prototype/0.1 ({s.bot_contact}) httpx" if s.bot_contact else "NewsAI-Prototype/0.1 httpx"
    with httpx.Client(timeout=15, headers={"User-Agent": ua}) as http:
        for q in queries[:3]:
            for name, fn in (
                ("pexels", (lambda q: _pexels(http, q, s.pexels_api_key)) if s.pexels_api_key else None),
                ("unsplash", (lambda q: _unsplash(http, q, s.unsplash_access_key)) if s.unsplash_access_key else None),
                ("wikimedia", (lambda q: _wikimedia(http, q)) if s.bot_contact else None),
            ):
                if fn is None:
                    continue
                try:
                    found.extend(fn(q))
                except Exception as e:  # noqa: BLE001
                    log.info("image search %s failed for %r: %s", name, q, e)
            if len(found) >= 9:
                break
    seen, unique = set(), []
    for c in found:
        if c["url"] and c["url"] not in seen:
            seen.add(c["url"])
            unique.append(c)
    unique = unique[:8]  # room left for the outlets' photos, which a new draft shows by default
    for ref in reference_images[:4]:
        url, outlet, link = (ref, None, None) if isinstance(ref, str) else ref
        if url and url not in seen:
            seen.add(url)
            unique.append(source_candidate(url, outlet, link))
    return unique
