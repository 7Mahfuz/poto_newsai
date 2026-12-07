"""Magazine builder: browse Potomac24's published posts (WordPress REST API) by date, section, tag and topic, then
lay the picked ones out as a magazine issue: HTML (preview, download, browser print), PDF (WeasyPrint) or Word.

The site is read through its public REST API, the same one the Potomac24 mobile app uses. Set MAGAZINE_WP_BASE to
point somewhere else (for example the Cloudflare worker mirror) if the site's firewall ever blocks this server.
"""

from __future__ import annotations

import html as htmlmod
import io
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from pydantic import BaseModel, Field

from app.config import get_settings
from app.services.fetch.http import check_url_allowed

# Homepage layout slots and "Uncategorized": never a section name, never offered as a filter.
HIDDEN_CATEGORIES = {1, 181, 182, 192, 193}
# Offered as a filter ("Editor's picks") but never used as an article's section name.
SPECIAL_CATEGORIES = {173}
MAX_ARTICLES = 60
MAX_IMAGES = 150
MAX_IMAGE_BYTES = 8_000_000
IMAGE_MAX_WIDTH = 1400  # px: plenty for A4 at print quality, keeps PDFs and Word files small
LIST_FIELDS = "id,date,date_gmt,link,title,excerpt,categories,tags,_links.wp:featuredmedia,_embedded"
CARD_SIZES = ("medium_large", "large", "medium", "full")
PRINT_SIZES = ("large", "full", "medium_large", "medium")


class WPError(Exception):
    """The site could not be read (network error, firewall, unexpected answer)."""


class PdfEngineMissing(Exception):
    """WeasyPrint or its system libraries (Pango) are not installed on this server."""


# ---------------------------------------------------------------------------------------------------------------
# WordPress access (small in-memory cache: the same filters are asked for again while paging and previewing)

_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()
CACHE_MAX = 300


def _cached(key: str, ttl: float, load):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = load()
    with _cache_lock:
        _cache[key] = (now, value)
        if len(_cache) > CACHE_MAX:
            for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[: len(_cache) - CACHE_MAX]:
                _cache.pop(k, None)
    return value


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _http_client() -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        headers={"User-Agent": s.http_user_agent, "Accept": "application/json"},
        timeout=httpx.Timeout(20.0, connect=8.0),
        follow_redirects=True,
    )


def _wp(path: str, params: dict) -> tuple[object, httpx.Headers, int]:
    """GET a WordPress REST path. Returns (json, headers, status); raises WPError when the site can't be read."""
    base = get_settings().magazine_wp_base.rstrip("/")
    try:
        with _http_client() as http:
            r = http.get(f"{base}{path}", params=params)
    except httpx.HTTPError as e:
        raise WPError(f"Couldn't reach Potomac24 ({type(e).__name__}). Try again in a moment.") from e
    if r.status_code in (401, 403, 429, 503):
        raise WPError(
            f"Potomac24 refused the request (HTTP {r.status_code}). Its firewall may be blocking this server; "
            "try again later, or set MAGAZINE_WP_BASE to a mirror of the site's API."
        )
    if r.status_code >= 500:
        raise WPError(f"Potomac24 had a server error (HTTP {r.status_code}). Try again in a moment.")
    if "json" not in r.headers.get("content-type", ""):
        raise WPError("Potomac24 answered with a web page instead of data (likely a firewall check).")
    try:
        data = r.json()
    except ValueError as e:
        raise WPError("Potomac24 sent data that couldn't be read.") from e
    return data, r.headers, r.status_code


def _all_terms(path: str, fields: str) -> list[dict]:
    out: list[dict] = []
    for page in range(1, 6):
        data, headers, status = _wp(path, {"per_page": 100, "page": page, "_fields": fields})
        if status == 400 or not isinstance(data, list):
            break
        out.extend(data)
        if page >= int(headers.get("x-wp-totalpages") or 1):
            break
    return out


def text(fragment: str | None) -> str:
    """HTML fragment -> plain text (entities decoded, whitespace collapsed)."""
    if not fragment:
        return ""
    plain = BeautifulSoup(fragment, "lxml").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", htmlmod.unescape(plain)).strip()


def taxonomy() -> dict:
    """Sections (categories, as a parent/child tree) and tags that can be used as filters."""

    def load() -> dict:
        cats = _all_terms("/categories", "id,name,parent,count")
        tags = _all_terms("/tags", "id,name,count")
        return {
            "categories": [
                {
                    "id": c["id"],
                    "name": text(c.get("name")),
                    "parent": c.get("parent") or 0,
                    "count": c.get("count") or 0,
                    "special": c["id"] in SPECIAL_CATEGORIES,
                }
                for c in cats
                if c["id"] not in HIDDEN_CATEGORIES
            ],
            "tags": sorted(
                ({"id": t["id"], "name": text(t.get("name")), "count": t.get("count") or 0} for t in tags if t.get("count")),
                key=lambda t: (-t["count"], t["name"].lower()),
            ),
        }

    return _cached("taxonomy", 600, load)


def _category_names() -> dict[int, str]:
    return {c["id"]: c["name"] for c in taxonomy()["categories"]}


def with_children(ids: list[int], categories: list[dict]) -> list[int]:
    """A section filter includes its sub-sections (as the app does): Events also finds Funding and Workshops."""
    children: dict[int, list[int]] = defaultdict(list)
    for c in categories:
        children[c["parent"]].append(c["id"])
    out: list[int] = []
    queue = list(ids)
    while queue and len(out) < 80:
        cid = queue.pop(0)
        if cid in out:
            continue
        out.append(cid)
        queue.extend(children.get(cid, []))
    return out


def section_name(categories: list[int], names: dict[int, str]) -> str:
    for cid in categories:
        if cid not in HIDDEN_CATEGORIES and cid not in SPECIAL_CATEGORIES and cid in names:
            return names[cid]
    return "News"


def _post_date(p: dict) -> datetime | None:
    raw = p.get("date_gmt") or p.get("date")
    if not raw:
        return None
    try:
        d = datetime.fromisoformat(raw.replace("Z", ""))
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc) if p.get("date_gmt") else d


def featured_image(p: dict, sizes: tuple[str, ...]) -> tuple[str | None, str]:
    """(url, alt) of the post's featured image in the first available size."""
    media = ((p.get("_embedded") or {}).get("wp:featuredmedia") or [None])[0]
    if not isinstance(media, dict) or media.get("code"):
        return None, ""
    alt = text(media.get("alt_text"))
    available = (media.get("media_details") or {}).get("sizes") or {}
    for name in sizes:
        url = (available.get(name) or {}).get("source_url")
        if url:
            return url, alt
    return media.get("source_url"), alt


def excerpt(p: dict, limit: int = 320) -> str:
    s = text((p.get("excerpt") or {}).get("rendered"))
    s = re.sub(r"\s*(\[(…|&hellip;|\.\.\.)\]|Read more.*|Continue reading.*)$", "", s, flags=re.I).strip()
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s


def card(p: dict, names: dict[int, str]) -> dict:
    d = _post_date(p)
    cats = [c for c in (p.get("categories") or []) if isinstance(c, int)]
    img, _alt = featured_image(p, CARD_SIZES)
    return {
        "id": p["id"],
        "title": text((p.get("title") or {}).get("rendered")) or "(untitled)",
        "excerpt": excerpt(p),
        "date": d.isoformat() if d else None,
        "link": p.get("link") or "",
        "image": img,
        "categories": cats,
        "tags": [t for t in (p.get("tags") or []) if isinstance(t, int)],
        "section": section_name(cats, names),
        "editors_pick": any(c in SPECIAL_CATEGORIES for c in cats),
    }


def search_posts(
    *,
    after: date | None = None,
    before: date | None = None,
    categories: list[int] | None = None,
    tags: list[int] | None = None,
    q: str = "",
    page: int = 1,
    per_page: int = 24,
) -> dict:
    """One page of published posts matching the filters, newest first, as cards."""
    tax = taxonomy()
    params: dict[str, object] = {
        "_embed": "wp:featuredmedia",
        "_fields": LIST_FIELDS,
        "per_page": per_page,
        "page": page,
        "orderby": "date",
    }
    if after:
        params["after"] = f"{after.isoformat()}T00:00:00"
    if before:
        params["before"] = f"{before.isoformat()}T23:59:59"
    if categories:
        params["categories"] = ",".join(str(c) for c in with_children(categories, tax["categories"]))
    if tags:
        params["tags"] = ",".join(str(t) for t in tags)
    if q.strip():
        params["search"] = q.strip()[:120]

    def load() -> dict:
        data, headers, status = _wp("/posts", params)
        if status == 400 or not isinstance(data, list):  # past the last page
            return {"items": [], "total": 0 if page == 1 else None, "total_pages": page - 1, "page": page}
        names = {c["id"]: c["name"] for c in tax["categories"]}
        return {
            "items": [card(p, names) for p in data if isinstance(p, dict) and "id" in p],
            "total": int(headers.get("x-wp-total") or len(data)),
            "total_pages": int(headers.get("x-wp-totalpages") or 1),
            "page": page,
        }

    key = "posts:" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return _cached(key, 120, load)


def fetch_full_posts(ids: list[int]) -> dict[int, dict]:
    """Full posts (content included) by id; each is cached for 10 minutes so previews and exports stay quick."""
    out: dict[int, dict] = {}
    missing: list[int] = []
    now = time.monotonic()
    with _cache_lock:
        for pid in ids:
            hit = _cache.get(f"post:{pid}")
            if hit and now - hit[0] < 600:
                out[pid] = hit[1]  # type: ignore[assignment]
            else:
                missing.append(pid)
    for i in range(0, len(missing), 50):
        chunk = missing[i : i + 50]
        data, _h, status = _wp(
            "/posts", {"include": ",".join(map(str, chunk)), "per_page": len(chunk), "_embed": "wp:featuredmedia"}
        )
        if status == 400 or not isinstance(data, list):
            continue
        with _cache_lock:
            for p in data:
                if isinstance(p, dict) and isinstance(p.get("id"), int):
                    out[p["id"]] = p
                    _cache[f"post:{p['id']}"] = (now, p)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Article clean-up: WordPress content carries theme markup, embeds, lazy-load attributes and inline styles.

KEEP_TAGS = {
    "p", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote", "strong", "b", "em", "i", "a", "img",
    "figure", "figcaption", "br", "table", "thead", "tbody", "tr", "th", "td", "sup", "sub",
}
DROP_TAGS = [
    "script", "style", "iframe", "noscript", "form", "svg", "button", "input", "select", "textarea", "video",
    "audio", "object", "embed", "canvas", "nav", "aside", "template",
]
_SIZE_SUFFIX = re.compile(r"-\d+x\d+(?=\.\w+$)")


def _image_key(url: str) -> str:
    """The same upload in another size: photo-768x512.jpg and photo.jpg compare equal."""
    return _SIZE_SUFFIX.sub("", urlparse(url).path.lower())


def clean_body(content_html: str, page_url: str = "", skip_image: str | None = None) -> str:
    soup = BeautifulSoup(content_html or "", "lxml")
    for t in soup.find_all(DROP_TAGS):
        t.decompose()
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    skip = _image_key(skip_image) if skip_image else None
    for t in soup.find_all(True):
        if t.name in ("html", "body") or t.decomposed:
            continue
        if t.name == "h1":
            t.name = "h2"
        if t.name not in KEEP_TAGS:
            t.unwrap()
            continue
        attrs: dict[str, str] = {}
        if t.name == "a":
            href = urljoin(page_url, (t.get("href") or "").strip())
            if href.startswith(("http://", "https://", "mailto:")):
                attrs = {"href": href, "target": "_blank", "rel": "noopener"}
        elif t.name == "img":
            src = t.get("data-src") or t.get("data-lazy-src") or t.get("src") or ""
            src = urljoin(page_url, src.strip())
            if not src.startswith(("http://", "https://")) or (skip and _image_key(src) == skip):
                t.decompose()
                continue
            attrs = {"src": src, "alt": t.get("alt") or ""}
        t.attrs = attrs
    # Drop what is left empty (a figure whose image was the hero, spacer paragraphs).
    for t in soup.find_all(["p", "figure", "li", "blockquote", "h2", "h3", "h4", "h5", "h6"]):
        if not t.decomposed and not t.get_text(strip=True) and not t.find("img"):
            t.decompose()
    root = soup.body or soup
    return root.decode_contents().strip()


# ---------------------------------------------------------------------------------------------------------------
# The issue


class MagazineOptions(BaseModel):
    post_ids: list[int] = Field(min_length=1, max_length=MAX_ARTICLES)
    title: str = Field("Potomac24 Magazine", max_length=120)
    subtitle: str = Field("", max_length=200)
    issue_date: date | None = None
    intro: str = Field("", max_length=3000)
    layout: Literal["single", "columns"] = "single"
    group_by_section: bool = False
    full_text: bool = True
    cover_post_id: int | None = None
    # Cover: a built-in design, the editor's own HTML template, or an uploaded image as the whole page.
    cover_style: Literal["classic", "bold", "minimal", "mosaic", "split", "custom", "upload"] = "classic"
    cover_kicker: str = Field("", max_length=60)
    cover_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    cover_lines: bool = True
    cover_html: str = Field("", max_length=60_000)
    # An image uploaded through /api/uploads: the whole cover (cover_style "upload") or the cover photo.
    cover_upload_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    cover_upload_role: Literal["page", "photo"] = "page"
    # A small QR code set into the story's text (like a drop cap) that opens the story on potomac24.com:
    # at the start of the text (top right) or beside its last paragraph (bottom right).
    qr_code: bool = True
    qr_position: Literal["top-right", "bottom-right"] = "bottom-right"
    # Look of the inside pages (the cover keeps its own design): colours, typeface and text size.
    design_theme: Literal["classic", "leaf"] = "classic"
    font_family: Literal["georgia", "times", "arial", "verdana"] = "georgia"
    text_size: Literal["small", "medium", "large"] = "medium"


@dataclass
class Article:
    id: int
    title: str
    section: str
    date: datetime | None
    link: str
    image: str | None
    image_alt: str
    excerpt: str
    body_html: str


@dataclass
class Issue:
    options: MagazineOptions
    articles: list[Article]
    cover_image: str | None
    missing: list[int] = field(default_factory=list)
    # The uploaded cover image: public URL (for HTML) and its bytes (for PDF and Word, never fetched over HTTP).
    cover_upload_url: str | None = None
    cover_upload_data: bytes | None = None

    def attach_upload(self, url: str, data: bytes) -> None:
        """Use an uploaded image: as the whole cover, or (role "photo") as the cover photo of the chosen design."""
        self.cover_upload_url, self.cover_upload_data = url, data
        if self.options.cover_style != "upload" and self.options.cover_upload_role == "photo":
            self.cover_image = url

    def preloaded_images(self) -> dict[str, tuple[bytes, str]]:
        if not (self.cover_upload_url and self.cover_upload_data):
            return {}
        hit = normalize_image(self.cover_upload_data)
        return {self.cover_upload_url: hit} if hit else {}

    @property
    def issue_date(self) -> date:
        return self.options.issue_date or date.today()

    def sections(self) -> list[tuple[str, list[Article]]]:
        """Articles in reading order, as (section, articles) runs. Ungrouped: one run per change of section."""
        runs: list[tuple[str, list[Article]]] = []
        for a in self.articles:
            if runs and runs[-1][0] == a.section:
                runs[-1][1].append(a)
            else:
                runs.append((a.section, [a]))
        return runs


def build_issue(opts: MagazineOptions) -> Issue:
    ids = list(dict.fromkeys(opts.post_ids))  # keep the editor's order, drop repeats
    posts = fetch_full_posts(ids)
    names = _category_names()
    articles: list[Article] = []
    for pid in ids:
        p = posts.get(pid)
        if not p:
            continue
        img, alt = featured_image(p, PRINT_SIZES)
        link = p.get("link") or ""
        body = clean_body((p.get("content") or {}).get("rendered") or "", link, skip_image=img)
        ex = excerpt(p, limit=600)
        if not opts.full_text or not body:
            body = f"<p>{htmlmod.escape(ex)}</p>" if ex else ""
        articles.append(
            Article(
                id=pid,
                title=text((p.get("title") or {}).get("rendered")) or "(untitled)",
                section=section_name([c for c in p.get("categories") or [] if isinstance(c, int)], names),
                date=_post_date(p),
                link=link,
                image=img,
                image_alt=alt,
                excerpt=ex,
                body_html=body,
            )
        )
    if opts.group_by_section:
        first_seen: dict[str, int] = {}
        for i, a in enumerate(articles):
            first_seen.setdefault(a.section, i)
        articles.sort(key=lambda a: first_seen[a.section])  # stable: the editor's order within a section
    cover = next((a.image for a in articles if a.id == opts.cover_post_id and a.image), None)
    cover = cover or next((a.image for a in articles if a.image), None)
    return Issue(options=opts, articles=articles, cover_image=cover, missing=[i for i in ids if i not in posts])


def qr_for(url: str):
    """The QR code of a story's web address, or None when the address isn't a web link."""
    if not url.startswith(("http://", "https://")):
        return None
    import segno

    return segno.make(url, error="m")


def qr_png(url: str) -> bytes | None:
    """PNG bytes of the QR code (for Word)."""
    qr = qr_for(url)
    if qr is None:
        return None
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=8, border=1, dark="#1c1a17", light="#ffffff")
    return buf.getvalue()


def body_with_qr(a: Article, o: MagazineOptions) -> str:
    """The story's text with its QR code floated to the right inside it, so the text wraps around the code (as around
    a drop cap). Top right: before the first paragraph. Bottom right: before the last paragraph, so the code ends up
    beside the closing lines. Unchanged when the code is off or the story has no web link."""
    qr = qr_for(a.link) if o.qr_code else None
    if qr is None:
        return a.body_html
    uri = qr.svg_data_uri(scale=4, border=1, dark="#1c1a17", light="#ffffff")
    code = f'<div class="qr"><img src="{_e(uri)}" alt="QR code: read this story online"></div>'
    if o.qr_position == "top-right":
        return code + a.body_html
    soup = BeautifulSoup(a.body_html, "lxml")
    root = soup.body or soup
    paragraphs = root.find_all("p", recursive=False)
    marker = BeautifulSoup(code, "lxml").div
    if paragraphs:
        paragraphs[-1].insert_before(marker)
    else:
        root.append(marker)
    return root.decode_contents()


def long_date(d: date | datetime | None) -> str:
    return f"{d:%B} {d.day}, {d.year}" if d else ""


def short_date(d: date | datetime | None) -> str:
    return f"{d:%b} {d.day}, {d.year}" if d else ""


CSS = """
:root { --accent: #b24a26; --ink: #1c1a17; --muted: #6e6860; --rule: #e4ded6; --paper: #fbfaf7; }
* { box-sizing: border-box; }
html { background: #ece8e1; }
body { margin: 0; color: var(--ink); font-family: Georgia, 'Liberation Serif', 'DejaVu Serif', 'Times New Roman', serif;
  font-size: 11pt; line-height: 1.55; }
.sans, .kicker, .meta, .masthead, .issue, .toc, .section-band, .readmore, .colophon, figcaption {
  font-family: 'Helvetica Neue', Arial, 'Liberation Sans', 'DejaVu Sans', sans-serif; }
a { color: var(--accent); text-decoration: none; }
img { max-width: 100%; height: auto; }
.sheet { max-width: 210mm; margin: 24px auto; background: var(--paper); box-shadow: 0 10px 30px rgba(0,0,0,.12); }

/* Cover: one A4 page; the design inside it (built-in or custom) is a .cv block filling the page. */
.cover { position: relative; width: 100%; height: 297mm; overflow: hidden; background: #fff; }
.cover .cv { position: absolute; top: 0; left: 0; right: 0; bottom: 0; overflow: hidden; }
.cover .cv * { box-sizing: border-box; }
.cover-upload { background: #111; }
.cover-upload img { display: block; width: 100%; height: 100%; max-width: none; object-fit: cover; }
body.cover-only { background: #fff; }
.cover-only .sheet { margin: 0; box-shadow: none; max-width: 210mm; }

/* Contents */
.contents { padding: 18mm 18mm 14mm; }
.contents h2 { font-size: 26pt; margin: 0 0 4mm; }
.intro { font-size: 12.5pt; color: #3b3732; border-left: 3px solid var(--accent); padding-left: 5mm; margin: 0 0 8mm; white-space: pre-line; }
.toc { list-style: none; padding: 0; margin: 0; font-size: 10.5pt; }
.toc .toc-section { margin: 6mm 0 2mm; font-size: 8.5pt; letter-spacing: .2em; text-transform: uppercase; color: var(--accent); font-weight: 700; }
.toc li.entry { border-bottom: 1px solid var(--rule); padding: 2.2mm 0; }
.toc a { color: var(--ink); display: flex; gap: 4mm; justify-content: space-between; }
.toc .t { font-weight: 600; }
.toc .d { color: var(--muted); white-space: nowrap; font-size: 9pt; }

/* Stories */
.story { padding: 16mm 18mm 12mm; border-top: 1px solid var(--rule); }
.section-band { display: inline-block; background: var(--accent); color: #fff; font-size: 8pt; font-weight: 700;
  letter-spacing: .22em; text-transform: uppercase; padding: 1.2mm 3mm; margin-bottom: 5mm; }
.kicker { font-size: 8.5pt; letter-spacing: .2em; text-transform: uppercase; color: var(--accent); font-weight: 700; }
.story h2 { font-size: 24pt; line-height: 1.12; margin: 2mm 0 3mm; }
.meta { font-size: 9pt; color: var(--muted); margin-bottom: 6mm; }
.hero { margin: 0 0 6mm; }
.hero img { width: 100%; max-height: 120mm; object-fit: cover; display: block; }
.hero figcaption, figcaption { font-size: 8.5pt; color: var(--muted); margin-top: 1.5mm; }
.body p { margin: 0 0 3.2mm; text-align: justify; hyphens: auto; }
/* Drop cap on screen only: WeasyPrint can't lay out a floated ::first-letter in every paragraph. */
@media screen { .body > p:first-of-type::first-letter { float: left; font-size: 38pt; line-height: .9; padding: 1mm 2mm 0 0; color: var(--accent); font-weight: 700; } }
.body h2, .body h3, .body h4, .body h5, .body h6 { font-size: 13pt; margin: 6mm 0 2mm; break-after: avoid; }
.body blockquote { margin: 5mm 0; padding: 1mm 0 1mm 5mm; border-left: 3px solid var(--accent); font-style: italic; color: #3b3732; }
.body figure { margin: 5mm 0; break-inside: avoid; }
.body img { display: block; margin: 0 auto; break-inside: avoid; }
.body ul, .body ol { padding-left: 6mm; margin: 0 0 3.2mm; }
.body table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 4mm 0; }
.body td, .body th { border: 1px solid var(--rule); padding: 1.5mm 2mm; vertical-align: top; }
.layout-columns .body { column-count: 2; column-gap: 8mm; column-rule: 1px solid var(--rule); }
.layout-columns .body h2, .layout-columns .body h3 { column-span: none; }
.readmore { font-size: 9pt; color: var(--muted); margin-top: 6mm; padding-top: 3mm; border-top: 1px solid var(--rule); word-break: break-all; }
/* QR code of the story's web address: a small float inside the text, which wraps around it. */
.body { display: flow-root; }
.qr { float: right; width: 20mm; margin: 1mm 0 2mm 5mm; break-inside: avoid; }
.qr img { display: block; width: 20mm; height: 20mm; max-width: none; margin: 0; }
.cover, .cover *, .section-band { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.colophon { text-align: center; font-size: 8.5pt; color: var(--muted); padding: 10mm 18mm 14mm; }

@page { size: A4; margin: 16mm 16mm 18mm;
  @bottom-left { content: "POTOMAC24"; font: 700 7.5pt 'Helvetica Neue', Arial, 'Liberation Sans', 'DejaVu Sans', sans-serif; letter-spacing: .25em; color: #b24a26; }
  @bottom-right { content: counter(page); font: 8pt 'Helvetica Neue', Arial, 'Liberation Sans', 'DejaVu Sans', sans-serif; color: #6e6860; } }
@page cover { margin: 0; @bottom-left { content: none; } @bottom-right { content: none; } }

@media print {
  html, body { background: #fff; }
  .sheet { max-width: none; margin: 0; box-shadow: none; background: #fff; }
  .cover { page: cover; height: 297mm; min-height: 0; break-after: page; }
  .contents, .story { padding: 0; border-top: 0; }
  .story { break-before: page; }
  .story h2, .meta, .kicker, .section-band { break-after: avoid; }
  .contents h2 { margin-top: 4mm; }
  /* WeasyPrint fills in page numbers; browsers don't support target-counter and show none. */
  .toc .pg::after { content: " · p. " target-counter(attr(data-ref), page); }
  .colophon { padding: 8mm 0 0; }
}
"""


def _e(s: str | None) -> str:
    return htmlmod.escape(s or "", quote=True)


# Colours of the inside pages. "leaf" is the soft green, eye-friendly look (also a tint on the PDF page).
THEMES = {
    "classic": {"accent": "#b24a26", "ink": "#1c1a17", "muted": "#6e6860", "rule": "#e4ded6", "paper": "#fbfaf7", "desk": "#ece8e1", "page": "#ffffff"},
    "leaf": {"accent": "#3b7a4a", "ink": "#1d2a1b", "muted": "#566652", "rule": "#cfdcc0", "paper": "#f4f8ec", "desk": "#dfe9d1", "page": "#f4f8ec"},
}
# Typefaces: widely installed ones for Word readers; the server has metric-alike Liberation/DejaVu faces for the PDF.
FONTS = {
    "georgia": ("Georgia", "Georgia, 'Liberation Serif', 'DejaVu Serif', 'Times New Roman', serif"),
    "times": ("Times New Roman", "'Times New Roman', 'Liberation Serif', Times, serif"),
    "arial": ("Arial", "Arial, 'Helvetica Neue', 'Liberation Sans', 'DejaVu Sans', sans-serif"),
    "verdana": ("Verdana", "Verdana, 'DejaVu Sans', 'Liberation Sans', sans-serif"),
}
TEXT_SCALE = {"small": 0.92, "medium": 1.0, "large": 1.15}
_SANS_STACK = "'Helvetica Neue', Arial, 'Liberation Sans', 'DejaVu Sans', sans-serif"


def design_css(o: MagazineOptions) -> str:
    """Style overrides for the chosen colours, typeface and text size (appended after the base CSS)."""
    t, k = THEMES[o.design_theme], TEXT_SCALE[o.text_size]

    def pt(n: float) -> str:
        return f"{round(n * k, 2)}pt"

    leaf = o.design_theme == "leaf"
    page_bg = f"background: {t['page']};" if leaf else ""
    keep_colors = "body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }" if leaf else ""
    return f"""
:root {{ --accent: {t['accent']}; --ink: {t['ink']}; --muted: {t['muted']}; --rule: {t['rule']}; --paper: {t['paper']}; }}
html {{ background: {t['desk']}; }}
body {{ font-family: {FONTS[o.font_family][1]}; font-size: {pt(11)}; }}
.intro {{ font-size: {pt(12.5)}; }}
.toc {{ font-size: {pt(10.5)}; }}
.meta, .readmore {{ font-size: {pt(9)}; }}
.story h2 {{ font-size: {pt(24)}; }}
.contents h2 {{ font-size: {pt(26)}; }}
.body h2, .body h3, .body h4, .body h5, .body h6 {{ font-size: {pt(13)}; }}
.body table {{ font-size: {pt(9)}; }}
@page {{ size: A4; margin: 16mm 16mm 18mm; {page_bg}
  @bottom-left {{ content: "POTOMAC24"; font: 700 7.5pt {_SANS_STACK}; letter-spacing: .25em; color: {t['accent']}; }}
  @bottom-right {{ content: counter(page); font: 8pt {_SANS_STACK}; color: {t['muted']}; }} }}
@page cover {{ margin: 0; background: #fff; @bottom-left {{ content: none; }} @bottom-right {{ content: none; }} }}
@media print {{ html, body {{ background: {t['page']}; }} .sheet {{ background: {t['page']}; }} {keep_colors} }}
"""


def _head(title: str, extra_css: str = "") -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(title)}</title><style>{CSS}{extra_css}</style></head>"
    )


def render_cover_page(issue: Issue, *, style: str | None = None, custom_html: str | None = None) -> str:
    """Just the cover, as a page of its own (gallery thumbnails, and the starting point for custom designs)."""
    from app.services.magazine_covers import cover_section

    return (
        f'{_head(issue.options.title)}<body class="cover-only"><div class="sheet">'
        f"{cover_section(issue, style=style, custom_html=custom_html)}</div></body></html>"
    )


def render_html(issue: Issue) -> str:
    o = issue.options
    layout = "columns" if o.layout == "columns" else "single"
    from app.services.magazine_covers import cover_section

    parts: list[str] = [
        _head(o.title, design_css(o)),
        f'<body class="layout-{layout}"><div class="sheet">',
        cover_section(issue),
        '<section class="contents"><h2>In this issue</h2>',
        f'<p class="intro">{_e(o.intro)}</p>' if o.intro.strip() else "",
        '<ol class="toc">',
    ]
    runs = issue.sections()
    for section, arts in runs:
        if o.group_by_section:
            parts.append(f'<li class="toc-section">{_e(section)}</li>')
        for a in arts:
            label = short_date(a.date) if o.group_by_section else f"{section} · {short_date(a.date)}"
            parts.append(
                f'<li class="entry"><a href="#a-{a.id}"><span class="t">{_e(a.title)}</span>'
                f'<span class="d">{_e(label)}<span class="pg" data-ref="#a-{a.id}"></span></span></a></li>'
            )
    parts.append("</ol></section>")
    for section, arts in runs:
        for i, a in enumerate(arts):
            band = o.group_by_section and i == 0
            parts += [
                f'<article class="story" id="a-{a.id}">',
                f'<div class="section-band">{_e(section)}</div>' if band else f'<div class="kicker">{_e(a.section)}</div>',
                f"<h2>{_e(a.title)}</h2>",
                f'<div class="meta">{_e(long_date(a.date))}</div>',
                f'<figure class="hero"><img src="{_e(a.image)}" alt="{_e(a.image_alt)}"></figure>' if a.image else "",
                f'<div class="body">{body_with_qr(a, o)}</div>',
                f'<p class="readmore">Read online: <a href="{_e(a.link)}" target="_blank" rel="noopener">{_e(a.link)}</a></p>' if a.link else "",
                "</article>",
            ]
    parts += [
        f'<footer class="colophon">Compiled {_e(long_date(issue.issue_date))} from stories published on potomac24.com.</footer>',
        "</div></body></html>",
    ]
    return "\n".join(p for p in parts if p)


# ---------------------------------------------------------------------------------------------------------------
# Images for PDF and Word: fetched in parallel, downscaled, re-encoded as JPEG (or PNG when transparent).


def _fetch_image(url: str) -> tuple[bytes, str] | None:
    try:
        check_url_allowed(url)
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=6.0), follow_redirects=True,
                          headers={"User-Agent": get_settings().http_user_agent}) as http:
            r = http.get(url)
        if r.status_code != 200 or len(r.content) > MAX_IMAGE_BYTES:
            return None
        return normalize_image(r.content)
    except Exception:  # noqa: BLE001  (a missing photo must never fail the whole issue)
        return None


def normalize_image(data: bytes) -> tuple[bytes, str] | None:
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001
        return None
    if im.width > IMAGE_MAX_WIDTH:
        im = im.resize((IMAGE_MAX_WIDTH, max(1, round(im.height * IMAGE_MAX_WIDTH / im.width))))
    buf = io.BytesIO()
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im.convert("RGBA").save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png"
    im.convert("RGB").save(buf, "JPEG", quality=82, optimize=True, progressive=True)
    return buf.getvalue(), "image/jpeg"


def image_urls(issue: Issue) -> list[str]:
    from app.services.magazine_covers import remote_images

    urls: list[str] = []
    if issue.cover_image and issue.cover_image != issue.cover_upload_url:
        urls.append(issue.cover_image)
    if issue.options.cover_style == "custom":
        urls += remote_images(issue.options.cover_html)
    for a in issue.articles:
        if a.image:
            urls.append(a.image)
        urls += [m.get("src") for m in BeautifulSoup(a.body_html, "lxml").find_all("img") if m.get("src")]
    return list(dict.fromkeys(urls))[:MAX_IMAGES]


def data_uri(url: str) -> tuple[bytes, str] | None:
    """(bytes, media type) of a base64 or URL-encoded data: URI, or None when it can't be read."""
    import base64
    from urllib.parse import unquote_to_bytes

    head, sep, payload = url[5:].partition(",")
    if not sep:
        return None
    mime = head.split(";")[0] or "text/plain"
    try:
        data = base64.b64decode(payload) if head.endswith(";base64") else unquote_to_bytes(payload)
    except ValueError:
        return None
    return data, mime


def fetch_images(urls: list[str]) -> dict[str, tuple[bytes, str]]:
    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_fetch_image, urls))
    return {u: r for u, r in zip(urls, results) if r}


def render_pdf(issue: Issue) -> bytes:
    try:
        from weasyprint import HTML
        from weasyprint.urls import URLFetcher, URLFetcherResponse
    except (ImportError, OSError) as e:  # OSError: the Python package is there but Pango/GLib are not
        raise PdfEngineMissing(
            "The server PDF engine (WeasyPrint) isn't available on this server. Use “Print / Save as PDF” instead, "
            "or deploy with the updated Dockerfile."
        ) from e
    images = fetch_images(image_urls(issue))
    images.update(issue.preloaded_images())

    class Prefetched(URLFetcher):
        """Serves only the photos downloaded above (in parallel, size-checked, SSRF-guarded) and inline data: images
        (the logo); nothing else."""

        def fetch(self, url, headers=None):
            if url.startswith("data:"):
                inline = data_uri(url)
                if inline is None:
                    raise ValueError("unreadable data: URI")
                return URLFetcherResponse(url, inline[0], {"Content-Type": inline[1]})
            hit = images.get(url)
            if hit is None:
                raise ValueError(f"not prefetched: {url[:120]}")  # WeasyPrint skips it with a warning
            return URLFetcherResponse(url, hit[0], {"Content-Type": hit[1]})

    return HTML(string=render_html(issue), url_fetcher=Prefetched(), base_url="https://potomac24.com/").write_pdf()


def file_stem(issue: Issue) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", issue.options.title.lower()).strip("-")[:60] or "magazine"
    return f"{slug}-{issue.issue_date.isoformat()}"


def safe_text(s: str) -> str:
    """Characters Word's XML can't hold (control characters) removed."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", s)


def is_tag(node) -> bool:
    return isinstance(node, Tag)


def is_text(node) -> bool:
    return isinstance(node, NavigableString) and not isinstance(node, Comment)
