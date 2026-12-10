"""The links in a source page, for the editor: the way to apply or register, and every link in the article.

Stored on each source (`raw_articles.links`) as [{"url", "text", "kind"}], kind:
- "apply"    a way to apply, submit, enter or nominate (funding, pitch competitions)
- "register" a way to register, RSVP or buy tickets (events)
- "source"   the program's or event's own page (drafts written from a Funding / Pitch / Events card)
- "link"     any other link in the article's text

Only links in the article itself count as "link" (not the site's menus and footers); apply / register links
are taken from the whole page, since the button is often outside the article text.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import trafilatura

from app.services.fetch.http import is_public_http_url

MAX_LINKS = 40
# Sharing buttons and the like: not something the story points to.
_NOISE = re.compile(
    r"(facebook\.com/sharer|twitter\.com/intent|x\.com/intent|linkedin\.com/share|linkedin\.com/sharing|"
    r"pinterest\.com/pin|reddit\.com/submit|wa\.me/|api\.whatsapp\.com|addtoany\.com|/wp-login|/feed/?$|"
    r"/privacy|/terms|/cookie)",
    re.I,
)
_REGISTER = re.compile(r"\b(register|registration|rsvp|tickets?|sign ?up|save (?:my|your) (?:seat|spot))\b", re.I)
_REGISTER_URL = re.compile(r"[/=._-](register|registration|rsvp|tickets?)\b|eventbrite\.|lu\.ma/|luma\.com|meetup\.com", re.I)


def link_kind(url: str, text: str | None) -> str:
    """apply | register | link, from the link's words (or, when they say nothing, its address)."""
    from app.services.opportunities import APPLY_TEXT, APPLY_URL

    text = text or ""
    if _REGISTER.search(text):
        return "register"
    if APPLY_TEXT.search(text):
        return "apply"
    if _REGISTER_URL.search(url):
        return "register"
    if APPLY_URL.search(url):
        return "apply"
    return "link"


def _usable(url: str, page_url: str) -> bool:
    if not url or _NOISE.search(url) or not is_public_http_url(url):
        return False
    a, b = urlparse(url), urlparse(page_url)
    return not (a.netloc == b.netloc and a.path.rstrip("/") == b.path.rstrip("/"))  # the page itself / its anchors


def body_links(html: str, url: str) -> list[tuple[str, str]]:
    """(text, absolute url) for every link in the article's main text."""
    try:
        doc = trafilatura.bare_extraction(html, url=url, include_links=True, include_comments=False, favor_precision=True)
    except Exception:  # noqa: BLE001 - a page trafilatura can't parse just has no body links
        return []
    body = getattr(doc, "body", None) if doc is not None else None
    if body is None:
        return []
    out = []
    for ref in body.iter("ref"):
        target = (ref.get("target") or "").strip()
        if target and not target.startswith(("#", "mailto:", "tel:", "javascript:")):
            out.append((" ".join("".join(ref.itertext()).split())[:160], urljoin(url, target)))
    return out


def page_links(html: str, url: str) -> list[dict]:
    """Apply / register links first, then the article's other links; each address once."""
    from app.services.opportunities import apply_links

    seen: set[str] = set()
    action: list[dict] = []
    other: list[dict] = []
    for text, href in apply_links(html, url, limit=12) + body_links(html, url):
        key = href.split("#", 1)[0].rstrip("/")
        if key in seen or not _usable(href, url):
            continue
        seen.add(key)
        kind = link_kind(href, text)
        (action if kind != "link" else other).append({"url": href[:1500], "text": (text or "")[:160], "kind": kind})
    return (action + other)[:MAX_LINKS]


def action_links(links: list[dict] | None) -> list[dict]:
    """The apply / register links in a list (the source page's own link not included)."""
    return [x for x in links or [] if x.get("kind") in ("apply", "register")]
