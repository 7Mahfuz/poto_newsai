"""Web search without AI: DuckDuckGo (HTML page), Bing News RSS, Google (through Apify), SearXNG, Brave, Tavily, Exa
and ddgs.

Each provider returns plain search hits (url, title, snippet, date when it has one). `search()` asks the providers in
WEB_SEARCH_PROVIDERS order, merges their hits (the same page from two providers is one hit, listing both) and reports
each provider's error separately, so one failing never stops the others.

Free, no key: duckduckgo (html.duckduckgo.com, whose robots.txt allows programs; asked with our own honest
User-Agent through polite_get) and bing_news (RSS). Your own server: searxng. Keys (small free credits): brave,
tavily, exa. Apify credit (APIFY_TOKEN, off by default): apify_google, Google's own results read by Apify's Google
Search Results Scraper. ddgs (github.com/deedy5/ddgs) is off by default: it presents itself as a web browser.
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote_plus, unquote, urlparse, urlunparse

import httpx

from app.config import get_settings
from app.services import provider_prefs

log =logging.getLogger(__name__)

PROVIDERS = ("duckduckgo", "bing_news", "apify_google", "searxng", "brave", "tavily", "exa", "ddgs")
LABEL = {
    "duckduckgo": "DuckDuckGo", "bing_news": "Bing News", "apify_google": "Google (Apify)", "searxng": "SearXNG", "brave": "Brave Search",
    "tavily": "Tavily", "exa": "Exa", "ddgs": "ddgs (DuckDuckGo news)",
}
DDG_HTML = "https://html.duckduckgo.com/html/?q={}"
BING_NEWS = "https://www.bing.com/news/search?format=rss&q={}"
API_TIMEOUT = 20.0
APIFY_GOOGLE_WAIT = 120  # seconds Apify may take to search Google and answer


class SearchError(Exception):
    pass


@dataclass
class Hit:
    url: str
    title: str
    snippet: str = ""
    published_at: datetime | None = None
    source: str | None = None  # the outlet, when the provider names it
    image_url: str | None = None
    providers: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["published_at"] = self.published_at.isoformat() if self.published_at else None
        return d


# ---- which providers are usable ---------------------------------------------------------------------------
def ready(name: str) -> bool:
    """Whether the provider has what it needs to run: its key or server, the Apify token, the installed package."""
    s = get_settings()
    return {
        "duckduckgo": True,
        "bing_news": True,
        "apify_google": bool(s.apify_tokens),
        "searxng": bool(s.searxng_url.strip()),
        "brave": bool(s.brave_api_key.strip()),
        "tavily": bool(s.tavily_api_key.strip()),
        "exa": bool(s.exa_api_key.strip()),
        "ddgs": _ddgs_installed(),
    }.get(name, False)


def default_on(name: str) -> bool:
    """Whether it is switched on when Settings has no choice saved: the .env switches (the ones that cost credit or
    present themselves as a browser are off by default; the key-only providers are on as soon as they have a key)."""
    s = get_settings()
    return {
        "duckduckgo": s.duckduckgo_enabled,
        "bing_news": s.bing_news_enabled,
        "apify_google": s.apify_google_enabled,
        "ddgs": s.ddgs_enabled,
    }.get(name, True)


def configured(name: str) -> bool:
    """Usable now: it has what it needs and is switched on (the choice saved in Settings wins over .env)."""
    if name not in PROVIDERS or not ready(name):
        return False
    chosen = (provider_prefs.get("search").get("on") or {}).get(name)
    return default_on(name) if chosen is None else bool(chosen)


def _ddgs_installed() -> bool:
    try:
        import ddgs  # noqa: F401
    except ImportError:
        return False
    return True


def order() -> list[str]:
    """The providers in the order chosen in Settings, else WEB_SEARCH_PROVIDERS (unknown names dropped, missing ones appended)."""
    saved = provider_prefs.get("search").get("order")
    asked = [p.strip().lower() for p in (saved if isinstance(saved, list) else get_settings().web_search_providers.split(","))
             if isinstance(p, str) and p.strip()]
    first = [p for p in dict.fromkeys(asked) if p in PROVIDERS]
    return first + [p for p in PROVIDERS if p not in first]


def status() -> list[dict]:
    """Every provider, in the order used, with whether it is on and what it needs (for Settings)."""
    needs = {
        "duckduckgo": "Free, no key.",
        "bing_news": "Free, no key.",
        "apify_google": "Needs APIFY_TOKEN in .env. About $0.0045 a search from the Apify credit; each search takes about a minute.",
        "searxng": "Your own SearXNG server: SEARXNG_URL (docs/potomac24/SEARXNG_SETUP.md).",
        "brave": "BRAVE_API_KEY (api-dashboard.search.brave.com).",
        "tavily": "TAVILY_API_KEY (app.tavily.com).",
        "exa": "EXA_API_KEY (dashboard.exa.ai).",
        "ddgs": "Presents itself as a web browser." if _ddgs_installed()
                else "The ddgs package isn't installed on the server (pip install ddgs).",
    }
    return [{"key": p, "name": LABEL[p], "on": configured(p), "ready": ready(p), "needs": needs[p],
             "costs_credit": p == "apify_google"} for p in order()]


# ---- helpers ----------------------------------------------------------------------------------------------
def norm_url(url: str) -> str:
    """For merging: no scheme, no www., no query (tracking), no trailing slash."""
    p = urlparse(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    return urlunparse(("", host, p.path.rstrip("/"), "", "", "")).lstrip("/")


def _date(value) -> datetime | None:
    """ISO dates, RFC 2822 dates and "3 days ago" style ages, as UTC; None when it can't be read."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass
    m = re.match(r"(\d+)\s+(minute|hour|day|week)s?\s+ago", text, re.I)
    if m:
        unit = {"minute": "minutes", "hour": "hours", "day": "days", "week": "weeks"}[m.group(2).lower()]
        return datetime.now(timezone.utc) - timedelta(**{unit: int(m.group(1))})
    return None


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html_lib.unescape(text or ""))).strip()


def _api() -> httpx.Client:
    s = get_settings()
    return httpx.Client(headers={"User-Agent": s.http_user_agent, "Accept": "application/json"}, timeout=API_TIMEOUT,
                        follow_redirects=True)


def _check(r: httpx.Response, name: str) -> None:
    if r.status_code in (401, 403):
        raise SearchError(f"{LABEL[name]} refused the key (HTTP {r.status_code}). Check it in .env.")
    if r.status_code == 429:
        raise SearchError(f"{LABEL[name]} says too many searches (HTTP 429). Try again later.")
    if r.status_code >= 400:
        raise SearchError(f"{LABEL[name]} answered HTTP {r.status_code}: {r.text[:160]}")


# ---- providers --------------------------------------------------------------------------------------------
_DDG_RESULT = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>'
    r'(?:.*?class="result__snippet"[^>]*>(?P<snippet>.*?)</a>)?',
    re.S,
)


def _duckduckgo(query: str, limit: int) -> list[Hit]:
    from app.services.fetch.http import client, polite_get

    with client() as http:
        r = polite_get(http, DDG_HTML.format(quote_plus(query)))
    if r.status_code != 200:
        raise SearchError(f"DuckDuckGo answered HTTP {r.status_code}.")
    hits = []
    for m in _DDG_RESULT.finditer(r.text):
        href = html_lib.unescape(m.group("href"))
        if "uddg=" in href:  # DuckDuckGo's redirect: the real address is in uddg
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        if href.startswith("//"):
            href = "https:" + href
        if not href.startswith("http") or "duckduckgo.com/y.js" in href:  # ads
            continue
        hits.append(Hit(url=href, title=_clean(m.group("title")), snippet=_clean(m.group("snippet"))))
        if len(hits) >= limit:
            break
    if not hits and "result__a" not in r.text and "No results" not in r.text:
        raise SearchError("DuckDuckGo sent a page without results (it may be asking to slow down).")
    return hits


def _bing_news(query: str, limit: int) -> list[Hit]:
    from app.services.sources import fetch_source

    res = fetch_source(type="rss", url=BING_NEWS.format(quote_plus(query)), limit=limit)
    return [Hit(url=i.url, title=i.title or "", snippet=_clean(i.summary)[:400], published_at=i.published_at,
                source=urlparse(i.url).hostname, image_url=i.image_url) for i in res.items if i.url]


_GOOGLE_AGE = re.compile(r"^\s*((?:\d+\s+(?:minute|hour|day|week)s?\s+ago)|(?:[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}))\s*[—–-]+\s*")


def _apify_google(query: str, limit: int) -> list[Hit]:
    """Google's results for the past month, read by Apify's Google Search Results Scraper (one page, about 10
    results). Tokens are tried in turn: one refused or out of credit hands over to the next."""
    from app.services import social_posts

    s = get_settings()
    payload = {"queries": query, "maxPagesPerQuery": 1, "countryCode": s.apify_google_country or "us",
               "languageCode": "en", "searchLanguage": "en", "quickDateRange": "m1", "mobileResults": False,
               "saveHtml": False, "saveHtmlToKeyValueStore": False, "includeIcons": False}
    params = {"timeout": APIFY_GOOGLE_WAIT, "maxTotalChargeUsd": s.apify_max_charge_usd, "clean": "true", "format": "json"}
    last: Exception | None = None
    for token in social_posts.tokens():
        try:
            with social_posts._apify(token) as http:
                r = http.post(f"{social_posts.APIFY}/acts/{s.apify_google_actor}/run-sync-get-dataset-items",
                              params=params, json=payload, timeout=httpx.Timeout(APIFY_GOOGLE_WAIT + 30.0, connect=15.0))
                social_posts._check(r)
                pages = r.json()
            break
        except social_posts.TokenUnusable as e:
            last = e
            continue
        except social_posts.SocialError as e:
            raise SearchError(f"Google (Apify): {e}") from e
        except httpx.TimeoutException as e:
            raise SearchError(f"Google (Apify) took more than {APIFY_GOOGLE_WAIT} seconds.") from e
    else:
        raise SearchError(f"Google (Apify): {last or 'no APIFY_TOKEN.'}")
    hits = []
    for page in pages if isinstance(pages, list) else []:
        for x in (page.get("organicResults") or []) if isinstance(page, dict) else []:
            if not x.get("url"):
                continue
            snippet = _clean(x.get("description"))
            when = _date(x.get("date"))
            m = _GOOGLE_AGE.match(snippet)  # Google writes the date before the snippet: "3 days ago — ..."
            if m:
                when = when or _date(m.group(1)) or _date_words(m.group(1))
                snippet = snippet[m.end():]
            hits.append(Hit(url=x["url"], title=_clean(x.get("title")), snippet=snippet[:400], published_at=when,
                            source=urlparse(x["url"]).hostname))
    return hits[:limit]


def _date_words(text: str) -> datetime | None:
    """ "Dec 18, 2026" as UTC midnight."""
    for fmt in ("%b %d, %Y", "%b. %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _searxng(query: str, limit: int) -> list[Hit]:
    s = get_settings()
    headers = {"Authorization": f"Bearer {s.searxng_token}"} if s.searxng_token else {}
    with _api() as http:
        r = http.get(s.searxng_url.rstrip("/") + "/search", params={"q": query, "format": "json", "categories": "news"},
                     headers=headers)
    if r.status_code == 403:
        raise SearchError("SearXNG refused JSON. In its settings.yml add json under search: formats (see SEARXNG_SETUP.md).")
    _check(r, "searxng")
    return [Hit(url=x["url"], title=_clean(x.get("title")), snippet=_clean(x.get("content"))[:400],
                published_at=_date(x.get("publishedDate")), source=(x.get("engine") or None))
            for x in (r.json().get("results") or [])[:limit] if x.get("url")]


def _brave(query: str, limit: int) -> list[Hit]:
    with _api() as http:
        r = http.get("https://api.search.brave.com/res/v1/news/search",
                     params={"q": query, "count": min(limit, 20), "freshness": "pm"},
                     headers={"X-Subscription-Token": get_settings().brave_api_key.strip()})
    _check(r, "brave")
    out = []
    for x in r.json().get("results") or []:
        if x.get("url"):
            out.append(Hit(url=x["url"], title=_clean(x.get("title")), snippet=_clean(x.get("description"))[:400],
                           published_at=_date(x.get("page_age")) or _date(x.get("age")),
                           source=((x.get("meta_url") or {}).get("hostname"))))
    return out[:limit]


def _tavily(query: str, limit: int) -> list[Hit]:
    with _api() as http:
        r = http.post("https://api.tavily.com/search",
                      json={"query": query, "topic": "news", "days": 30, "max_results": min(limit, 20)},
                      headers={"Authorization": f"Bearer {get_settings().tavily_api_key.strip()}"})
    _check(r, "tavily")
    return [Hit(url=x["url"], title=_clean(x.get("title")), snippet=_clean(x.get("content"))[:400],
                published_at=_date(x.get("published_date")), source=urlparse(x["url"]).hostname)
            for x in (r.json().get("results") or [])[:limit] if x.get("url")]


def _exa(query: str, limit: int) -> list[Hit]:
    since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    with _api() as http:
        r = http.post("https://api.exa.ai/search",
                      json={"query": query, "numResults": min(limit, 20), "startPublishedDate": since},
                      headers={"x-api-key": get_settings().exa_api_key.strip()})
    _check(r, "exa")
    return [Hit(url=x["url"], title=_clean(x.get("title")), snippet=_clean(x.get("text") or x.get("summary"))[:400],
                published_at=_date(x.get("publishedDate")), source=urlparse(x["url"]).hostname)
            for x in (r.json().get("results") or [])[:limit] if x.get("url")]


def _ddgs(query: str, limit: int) -> list[Hit]:
    from ddgs import DDGS

    try:
        rows = DDGS(timeout=15).news(query, max_results=limit, timelimit="m") or []
    except Exception as e:  # noqa: BLE001 - "No results found." is an exception in ddgs
        if "no results" in str(e).lower():
            return []
        raise
    return [Hit(url=x["url"], title=_clean(x.get("title")), snippet=_clean(x.get("body"))[:400],
                published_at=_date(x.get("date")), source=x.get("source")) for x in rows if x.get("url")]


SEARCHERS = {
    "duckduckgo": _duckduckgo, "bing_news": _bing_news, "apify_google": _apify_google, "searxng": _searxng, "brave": _brave,
    "tavily": _tavily, "exa": _exa, "ddgs": _ddgs,
}


# ---- all together -----------------------------------------------------------------------------------------
def search(query: str, providers: list[str] | None = None, limit: int | None = None) -> dict:
    """Ask every usable provider (in parallel) and merge the hits, best-ranked first. Returns
    {"query", "hits": [Hit], "used": [names], "errors": {name: message}}."""
    query = " ".join((query or "").split())[:300]
    limit = limit or get_settings().web_search_max_results
    names = [p for p in (providers or order()) if p in SEARCHERS and configured(p)]
    out: dict = {"query": query, "hits": [], "used": names, "errors": {}}
    if not query or not names:
        return out

    def run(name: str) -> tuple[str, list[Hit] | None, str | None]:
        try:
            return name, SEARCHERS[name](query, limit), None
        except Exception as e:  # noqa: BLE001 - one provider failing never stops the others
            log.info("Web search %s failed for %r: %s", name, query, e)
            msg = str(e) if isinstance(e, SearchError) else f"{type(e).__name__}: {e}"
            return name, None, msg[:300]

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        results = list(pool.map(run, names))

    merged: dict[str, Hit] = {}
    ranked: list[tuple[int, int, str]] = []  # (rank within its provider, provider order, key): interleaves providers
    for p_index, (name, hits, err) in enumerate(results):
        if err:
            out["errors"][name] = err
            continue
        for rank, h in enumerate(hits or []):
            key = norm_url(h.url)
            if not key:
                continue
            if key in merged:
                m = merged[key]
                m.providers.append(name)
                m.published_at = m.published_at or h.published_at
                m.snippet = m.snippet or h.snippet
                m.source = m.source or h.source
                m.image_url = m.image_url or h.image_url
                continue
            h.providers = [name]
            merged[key] = h
            ranked.append((rank, p_index, key))
    out["hits"] = [merged[k] for _, _, k in sorted(ranked)]
    return out

