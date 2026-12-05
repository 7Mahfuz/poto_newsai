"""Funding programs and pitch competitions for the Funding / Pitch competitions pages.

Three ways in:
  * from a link: read the page, the AI fills in the facts, the editor checks them and saves;
  * search: look through recently collected articles and a few regional news searches for things like
    "applications open" or "pitch competition"; the AI keeps only real, still-open opportunities and saves
    them as "To review";
  * by hand.

The AI may only copy facts from the page: an amount, deadline or link it can't find stays empty.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote_plus, urljoin, urlparse

import httpx
import trafilatura
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting, Opportunity, RawArticle
from app.services.fetch.http import Blocked, client, is_public_http_url, polite_get, reset_breakers
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active
from app.services.sources import fetch_source

KINDS = ("funding", "pitch")
STATUSES = ("review", "approved", "hidden")
REGION_CODES = ("MD", "DC", "VA", "PA")
SEEN_KEY = "opportunity_seen_urls"  # links the AI already ruled out, so a search doesn't pay to read them twice
MAX_SEEN = 3000
MAX_PAGE_CHARS = 9000
MIN_PAGE_CHARS = 120
SEARCH_AI_LIMIT = 10  # most new links the AI reads in one search; the rest wait for the next search
COLLECTED_DAYS = 45  # how far back to look through articles NewsAI already collected
WORKERS = 4

# Regional news searches (Bing News RSS takes one exact phrase plus plain words; OR and brackets are ignored).
SEARCHES: dict[str, list[str]] = {
    "funding": [
        '"grant program" Maryland small business',
        '"applications open" Maryland startup',
        '"small business grant" Virginia',
        '"small business grant" Washington DC',
        '"funding opportunity" Maryland',
        '"grant program" Pennsylvania small business',
    ],
    "pitch": [
        '"pitch competition" Maryland',
        '"pitch competition" Baltimore',
        '"pitch competition" Virginia',
        '"pitch competition" Washington DC',
        '"pitch competition" Pennsylvania',
        '"startup competition" Maryland',
    ],
}

# What makes a collected article worth showing to the AI.
KEYWORDS: dict[str, re.Pattern] = {
    "funding": re.compile(
        r"\b(grants?|grant program|funding (opportunit|round|program)|call for (applications|proposals)"
        r"|applications? (are )?(now )?open|apply (now|by|today)|loan program|investment fund|accelerator)",
        re.IGNORECASE,
    ),
    "pitch": re.compile(
        r"\b(pitch (competition|night|event|contest|day|off)|pitch-off|startup competition"
        r"|business plan competition|demo day|shark tank)",
        re.IGNORECASE,
    ),
}

# Links on a page that are probably the way to apply: by their text (whole words, so "centers" doesn't count
# as "enter") or by their address (an /apply path, or a form or ticket site).
APPLY_TEXT = re.compile(
    r"\b(apply|application|register|registration|submit|nominate|nominations?|enter|entries|sign ?up|rsvp|tickets?)\b",
    re.IGNORECASE,
)
APPLY_URL = re.compile(
    r"[/=._-](apply|application|applications|register|registration|submit|submission|nominat\w*|rsvp|tickets?)\b"
    r"|eventbrite\.|typeform\.com|forms\.gle|docs\.google\.com/forms|submittable\.com|lu\.ma/|luma\.com|f6s\.com"
    r"|jotform\.com|airtable\.com|smapply\.",
    re.IGNORECASE,
)


class PageUnreadable(Exception):
    """The page couldn't be read: the message says why, in words an editor understands."""


# ---- Reading a page ----------------------------------------------------------------------------------------


@dataclass
class Page:
    url: str
    title: str | None
    text: str
    image_url: str | None
    links: list[tuple[str, str]] = field(default_factory=list)  # (link text, absolute url)


class _Links(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((" ".join("".join(self._text).split())[:120], self._href))
            self._href = None


def apply_links(html: str, base: str, limit: int = 15) -> list[tuple[str, str]]:
    """Links that look like a way to apply or register, as (text, absolute url)."""
    parser = _Links(base)
    try:
        parser.feed(html[:1_500_000])
    except Exception:  # noqa: BLE001 - broken HTML still yields the links read so far
        pass
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for text, href in parser.links:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(base, href)
        if not is_public_http_url(url) or url in seen:
            continue
        if APPLY_TEXT.search(text) or APPLY_URL.search(url):
            seen.add(url)
            out.append((text, url))
            if len(out) >= limit:
                break
    return out


def page_from_html(html: str, url: str) -> Page:
    doc = trafilatura.bare_extraction(html, url=url, with_metadata=True, favor_recall=True, include_comments=False)
    data = (doc if isinstance(doc, dict) else doc.as_dict()) if doc is not None else {}
    text = (data.get("text") or "").strip()
    return Page(url=url, title=data.get("title"), text=text[:MAX_PAGE_CHARS], image_url=data.get("image"), links=apply_links(html, url))


def read_page(url: str, http: httpx.Client | None = None) -> Page:
    own = http is None
    http = http or client()
    try:
        try:
            r = polite_get(http, url)
        except Blocked as e:
            raise PageUnreadable(
                "This site doesn't let NewsAI read it automatically. Fill in the details by hand; the link is kept."
            ) from e
        except httpx.TimeoutException as e:
            raise PageUnreadable("The site took too long to answer. Try again later, or fill in the details by hand.") from e
        except httpx.HTTPError as e:
            raise PageUnreadable(f"The page couldn't be opened ({type(e).__name__}). Check the link.") from e
        if r.status_code >= 400:
            raise PageUnreadable(f"The page answered with an error (HTTP {r.status_code}). Check the link.")
        if "html" not in r.headers.get("content-type", "html").lower():
            raise PageUnreadable("That link isn't a web page (it may be a PDF or a file). Fill in the details by hand.")
        page = page_from_html(r.text, str(r.url))
    finally:
        if own:
            http.close()
    if len(page.text) < MIN_PAGE_CHARS:
        raise PageUnreadable(
            "The page has almost no text NewsAI can read (it may need JavaScript or a login). Fill in the details by hand."
        )
    return page


# ---- Cleaning what the AI returns --------------------------------------------------------------------------


def _text(value, limit: int) -> str | None:
    if value is None:
        return None
    s = " ".join(str(value).split()).strip()
    if not s or s.lower() in {"null", "none", "n/a", "not stated", "unknown"}:
        return None
    return s[:limit]


def parse_day(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    s = str(value).strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def clean_region(value) -> str | None:
    s = _text(value, 80)
    if not s:
        return None
    if "national" in s.lower() or "nationwide" in s.lower():
        return "National"
    codes = [c for c in REGION_CODES if re.search(rf"\b{c}\b", s.upper())]
    return ", ".join(codes) or None


def clean_url(value) -> str | None:
    s = _text(value, 1500)
    return s if s and is_public_http_url(s) else None


def clean_fields(data: dict, kind_hint: str | None = None) -> dict:
    """The AI's answer as safe, trimmed opportunity fields."""
    kind = data.get("kind") if data.get("kind") in KINDS else (kind_hint if kind_hint in KINDS else "funding")
    return {
        "kind": kind,
        "title": _text(data.get("title"), 300) or "Untitled opportunity",
        "organizer": _text(data.get("organizer"), 200),
        "summary": _text(data.get("summary"), 1200),
        "details": _text(data.get("details"), 2500),
        "eligibility": _text(data.get("eligibility"), 1500),
        "amount": _text(data.get("amount"), 120),
        "deadline": parse_day(data.get("deadline")),
        "event_date": parse_day(data.get("event_date")),
        "location": _text(data.get("location"), 200),
        "region": clean_region(data.get("region")),
        "apply_url": clean_url(data.get("apply_url")),
    }


def closes_on(o) -> date | None:
    """The day after which it's no longer open: the deadline, or for a competition without one, its event day."""
    deadline = o["deadline"] if isinstance(o, dict) else o.deadline
    event_day = o["event_date"] if isinstance(o, dict) else o.event_date
    return deadline or event_day


def is_closed(o, today: date | None = None) -> bool:
    day = closes_on(o)
    return day is not None and day < (today or date.today())


# ---- The AI ------------------------------------------------------------------------------------------------


def ask_ai(db: Session, *, url: str, title: str | None, text: str, links: list[tuple[str, str]], kind_hint: str | None,
           today: date | None = None, system: str | None = None) -> tuple[dict, str]:
    """(raw AI answer, model). `system` lets a search reuse one prompt read across threads."""
    system = system or get_active(db, "opportunity_extract").system
    link_lines = "\n".join(f"- {t or '(no text)'} -> {u}" for t, u in links) or "(none found)"
    user = (
        f"TODAY: {(today or date.today()).isoformat()}\n"
        f"EDITOR EXPECTS: {kind_hint or 'either'} (a hint only; trust the text)\n"
        f"URL: {url}\nPAGE TITLE: {title or '(none)'}\n\nLINKS:\n{link_lines}\n\nTEXT:\n{text[:MAX_PAGE_CHARS]}"
    )
    return get_router().complete_json("opportunity_extract", system, user)


def image_credit_for(url: str | None) -> str | None:
    host = urlparse(url or "").hostname or ""
    host = host.removeprefix("www.")
    return f"From {host}: check you may use it before publishing" if host else None


def preview_from_link(db: Session, url: str, kind_hint: str | None) -> dict:
    """Read the page and let the AI fill in the form. Nothing is saved."""
    page = read_page(url)
    data, model = ask_ai(db, url=page.url, title=page.title, text=page.text, links=page.links, kind_hint=kind_hint)
    fields = clean_fields(data, kind_hint)
    return {
        **fields,
        "source_url": url,
        "image_url": clean_url(page.image_url),
        "image_credit": image_credit_for(page.image_url) if page.image_url else None,
        "is_opportunity": bool(data.get("is_opportunity")),
        "reason": _text(data.get("reason"), 300),
        "ai_model": model,
        "apply_links": [{"text": t, "url": u} for t, u in page.links[:8]],
    }


# ---- Search ------------------------------------------------------------------------------------------------


@dataclass
class Candidate:
    url: str
    title: str
    summary: str | None = None
    text: str | None = None
    image_url: str | None = None
    origin: str = "news search"


def _norm(url: str) -> str:
    return url.strip().rstrip("/").lower()


def load_seen(db: Session) -> list[str]:
    row = db.get(AppSetting, SEEN_KEY)
    return [u for u in (row.value if row and isinstance(row.value, list) else []) if isinstance(u, str)]


def remember_seen(db: Session, urls: list[str]) -> None:
    if not urls:
        return
    current = load_seen(db)
    have = {_norm(u) for u in current}
    current += [u for u in urls if _norm(u) not in have]
    current = current[-MAX_SEEN:]
    row = db.get(AppSetting, SEEN_KEY)
    if row is None:
        db.add(AppSetting(key=SEEN_KEY, value=current))
    else:
        row.value = current


def collected_candidates(db: Session, kind: str, now: datetime | None = None) -> list[Candidate]:
    """Recently collected articles whose headline or summary mentions the kind of opportunity."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=COLLECTED_DAYS)
    rows = db.execute(
        select(RawArticle.url, RawArticle.title, RawArticle.feed_summary, RawArticle.text, RawArticle.image_url)
        .where(RawArticle.fetched_at >= since, RawArticle.status != "manual")  # not transcripts or our own cards
        .order_by(RawArticle.fetched_at.desc())
        .limit(3000)
    ).all()
    pattern = KEYWORDS[kind]
    out = []
    for url, title, summary, text, image in rows:
        if pattern.search(f"{title} {summary or ''}"):
            out.append(Candidate(url=url, title=title, summary=summary, text=text, image_url=image, origin="collected news"))
    return out


def search_candidates(kind: str, http: httpx.Client) -> tuple[list[Candidate], list[str]]:
    out: list[Candidate] = []
    errors: list[str] = []
    for query in SEARCHES[kind]:
        url = f"https://www.bing.com/news/search?q={quote_plus(query)}&format=rss"
        try:
            res = fetch_source(type="rss", url=url, limit=15, http=http)
        except Exception as e:  # noqa: BLE001 - one failed search must not stop the others
            errors.append(f"News search “{query}” failed: {type(e).__name__}")
            continue
        for item in res.items:
            out.append(Candidate(url=item.url, title=item.title, summary=item.summary, image_url=item.image_url))
    return out, errors


@dataclass
class Checked:
    candidate: Candidate
    data: dict | None = None
    model: str | None = None
    page: Page | None = None
    error: str | None = None


def _check(db: Session, c: Candidate, kind: str, system: str, today: date, http: httpx.Client) -> Checked:
    page: Page | None = None
    text = c.text
    title = c.title
    links: list[tuple[str, str]] = []
    if not text or len(text) < 400:
        try:
            page = read_page(c.url, http)
            text, title, links = page.text, page.title or c.title, page.links
        except PageUnreadable:
            text = f"{c.title}\n\n{c.summary or ''}".strip()  # the headline and summary are still worth a look
    try:
        data, model = ask_ai(db, url=c.url, title=title, text=text or c.title, links=links, kind_hint=kind, today=today, system=system)
    except LLMError as e:
        return Checked(c, page=page, error=str(e))
    return Checked(c, data=data, model=model, page=page)


def discover(db: Session, kind: str, today: date | None = None) -> dict:
    """Search for new opportunities of this kind and save the real, still-open ones as "To review"."""
    today = today or date.today()
    known = {_norm(u) for u in db.scalars(select(Opportunity.source_url).where(Opportunity.source_url.is_not(None)))}
    known |= {_norm(u) for u in load_seen(db)}

    reset_breakers()
    with client() as http:
        found, errors = search_candidates(kind, http)
        candidates: list[Candidate] = []
        skipped_known = 0
        seen_now: set[str] = set()
        # Articles NewsAI already collected come first (their text is already here), then the news searches.
        for c in collected_candidates(db, kind) + found:
            key = _norm(c.url)
            if key in seen_now:
                continue
            seen_now.add(key)
            if key in known:
                skipped_known += 1
                continue
            candidates.append(c)
        to_check, later = candidates[:SEARCH_AI_LIMIT], candidates[SEARCH_AI_LIMIT:]

        system = get_active(db, "opportunity_extract").system
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(lambda c: _check(db, c, kind, system, today, http), to_check))

    added: list[Opportunity] = []
    ruled_out: list[str] = []
    closed = 0
    ai_errors = [r.error for r in results if r.error]
    for r in results:
        if r.error or r.data is None:
            continue
        fields = clean_fields(r.data, kind)
        if not r.data.get("is_opportunity"):
            ruled_out.append(r.candidate.url)
            continue
        if is_closed(fields, today):
            closed += 1
            ruled_out.append(r.candidate.url)
            continue
        image = clean_url((r.page.image_url if r.page else None) or r.candidate.image_url)
        o = Opportunity(
            **fields,
            status="review",
            source_url=r.candidate.url[:1500],
            image_url=image,
            image_credit=image_credit_for(image) if image else None,
            found_via="search",
            ai_model=r.model,
        )
        db.add(o)
        added.append(o)
    remember_seen(db, ruled_out)
    db.commit()

    if to_check and len(ai_errors) == len(to_check):
        raise LLMError(ai_errors[0])
    return {
        "kind": kind,
        "checked": len(to_check) - len(ai_errors),
        "added": added,
        "not_opportunities": len(ruled_out) - closed,
        "closed": closed,
        "already_known": skipped_known,
        "waiting": len(later),
        "errors": (errors + [f"The AI couldn't read {len(ai_errors)} link(s); they'll be tried again next time."] if ai_errors else errors),
    }
