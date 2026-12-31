"""The other pictures of a source: the ones inside its page, or a post's further photos.

Stored on each source (`raw_articles.images`) as [{"url", "alt"}]; None = never read. A new draft shows them under its
main picture when that picture is the source's own, and the editor moves or removes them there
(frontend/src/components/StoryBody.tsx). They are the outlet's photos: rights are confirmed before approving.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlsplit

import trafilatura
from sqlalchemy.orm import Session

from app.models import GeneratedArticle, RawArticle
from app.services import body_images, images
from app.services.fetch.rss import normalize_image_url

MAX_PER_PAGE = 12
MIN_SIDE = 200  # pixels, where the address says the size: smaller ones are icons and portraits of authors
_CHROME = re.compile(r"(?:^|[/_.-])(?:logos?|icons?|avatars?|gravatar|sprites?|badges?|banners?|adverts?|ads?|placeholder|spacer|pixel|emoji)(?=[/_.-]|$)", re.I)
_RESIZED = re.compile(r"(?:-\d{2,5}x\d{2,5}|-scaled)+(?=\.[a-z]{3,4}$)", re.I)
_FILE = re.compile(r"\.(?:jpe?g|png|webp|avif|gif)$", re.I)


def key(url: str) -> str:
    """The same photo in another size (WordPress and its picture servers) has the same key."""
    u = urlsplit(unquote(url))
    host, path = (u.hostname or "").lower(), u.path
    if re.fullmatch(r"i\d\.wp\.com", host):
        host, _, path = path.lstrip("/").partition("/")
        path = "/" + path
    path = _RESIZED.sub("", path)
    return f"{host.removeprefix('www.')}{path}".lower() + ("" if _FILE.search(path) or not u.query else f"?{u.query}")


def _small(url: str) -> bool:
    q = dict(parse_qsl(urlsplit(url).query))
    sizes = [int(n) for n in re.findall(r"\d+", " ".join(q.get(k, "") for k in ("resize", "fit", "w", "h", "width", "height")))]
    if m := re.search(r"-(\d{2,5})x(\d{2,5})\.[a-z]{3,4}$", urlsplit(url).path, re.I):
        sizes += [int(m.group(1)), int(m.group(2))]
    return any(0 < n < MIN_SIDE for n in sizes)


def on_page(html: str, url: str) -> list[dict]:
    """The photos inside the article's own text, in their order: not the site's logos, ads or related stories."""
    from app.services.web_check import STOCK_PHOTO

    doc = trafilatura.bare_extraction(html, url=url, include_images=True, include_comments=False, favor_precision=True)
    body = getattr(doc, "body", None) if doc is not None else None
    out: list[dict] = []
    seen: set[str] = set()
    for g in body.iter("graphic") if body is not None else ():
        src = normalize_image_url(g.get("src"), url)
        if not src or len(src) > 1500 or key(src) in seen:
            continue
        path = urlsplit(unquote(src)).path
        if path.lower().endswith((".gif", ".svg")) or _CHROME.search(path) or STOCK_PHOTO.search(src) or _small(src):
            continue
        seen.add(key(src))
        out.append({"url": src, "alt": " ".join((g.get("alt") or "").split())[:300]})
    return out[:MAX_PER_PAGE]


def from_urls(urls: list[str] | None) -> list[dict]:
    """A post's photos."""
    return [{"url": u, "alt": ""} for u in dict.fromkeys(urls or []) if u][:MAX_PER_PAGE]


def candidates(sources: list[RawArticle], known: list[dict] | None = None) -> list[dict]:
    """Each source's main picture, then the other photos of each, as entries for the draft's picture list."""
    seen = {key(c["url"]) for c in known or [] if c.get("url")}
    mains, others = [], []
    for a in sources:
        first = True
        for p in ([{"url": a.image_url}] if a.image_url else []) + list(a.images or []):
            if key(p["url"]) not in seen:
                seen.add(key(p["url"]))
                c = images.source_candidate(p["url"], a.source.name if a.source else None, a.url)
                if p.get("alt"):
                    c["alt"] = p["alt"]
                (mains if first else others).append(c)
            first = False
    return mains + others


def _line(c: dict) -> str:
    alt = re.sub(r"[\[\]\s]+", " ", c.get("alt") or "").strip()
    url = re.sub(r'[\s()<>"]', lambda m: f"%{ord(m.group()):02X}", c["url"])
    caption = " ".join((c.get("credit") or "").replace('"', "”").split())
    return f'![{alt}]({url} "{caption}")' if caption else f"![{alt}]({url})"


def under_main(body_md: str, image_url: str | None, cands: list[dict], sources: list[RawArticle]) -> tuple[str, int]:
    """(the story with a source's other photos at its start, how many were put there). The source is the one the main
    picture is from, or else the first with several photos. Photos already in the story stay where they are."""
    used = {key(u) for u in body_images.urls(body_md)} | ({key(image_url)} if image_url else set())
    listed = {key(c["url"]): c for c in cands if c.get("url")}

    def photos(a: RawArticle) -> list[str]:
        return [key(u) for u in dict.fromkeys([a.image_url, *(p["url"] for p in a.images or [])]) if u]

    several = [a for a in sources if len(set(photos(a))) > 1]
    several.sort(key=lambda a: not image_url or key(image_url) not in photos(a))
    if not several:
        return body_md, 0
    new = [listed[k] for k in dict.fromkeys(photos(several[0])) if k in listed and k not in used]
    if not new:
        return body_md, 0
    return "\n\n".join([*map(_line, new), body_md]), len(new)


def fetch(db: Session, a: GeneratedArticle) -> dict:
    """For the editor's button: read the source pages for their photos, list them, and put them under the main picture.
    {"read", "failed", "placed"}."""
    from app.services import daily_desk, draft_info

    stats = draft_info.read_links(db, a)  # one reading keeps both the links and the photos
    db.refresh(a, ["body_md", "image_url", "image_credit", "image_candidates"])  # the editor may have worked meanwhile
    daily_desk.add_photos(a, candidates(a.sources, a.image_candidates))
    a.body_md, placed = under_main(a.body_md, a.image_url, a.image_candidates or [], a.sources)
    db.commit()
    return {**stats, "placed": placed}
