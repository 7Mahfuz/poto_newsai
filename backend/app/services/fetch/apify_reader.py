"""Read pages and files that refuse the app, through Apify's Website Content Crawler.

Some sites turn the app away: tedcomd.com's Cloudflare answers HTTP 403 to it for its pages and PDF reports, and some
sites' robots.txt forbids programs. The owner chose (2026-12-21/22) to read every such page through Apify instead:
articles, organizations' news and events listings, linked reports. Two crawler runs at most, each for all of the
addresses still missing (measured on tedcomd.com, 2026-12-21):

1. plain downloads from Apify's ordinary addresses: about a minute and $0.004 (got the 1 MB PDF report);
2. what is still missing, in a real Firefox browser from residential addresses (APIFY_READER_PROXY), which bot
   blocks let through: about 15-60 seconds and $0.015 a page (got the program page Cloudflare refused in step 1).

What comes back is the page's HTML (scripts kept: event pages carry their events in them) or, for files (PDF), the
file the crawler saved to Apify's storage. `fetch` / `fetch_page` give those bytes to the app's own readers (as if
the app had downloaded them); `read` gives the extracted article. RSS/Atom feeds, sitemaps and JSON can't be read
this way: the crawler only returns web pages and documents.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from urllib.parse import unquote

import httpx

from app.config import get_settings
from app.services.extract import MAX_PDF_BYTES, Extracted, extract_response

log = logging.getLogger(__name__)

RUN_TIMEOUT = 240  # seconds one crawler run may take
MAX_URLS = 8  # addresses read in one run
REMEMBER = 30 * 60  # seconds a page read through Apify is kept: a draft's search and its sources never pay twice
# A bot block's own page ("Just a moment...") is not the page: step 2 tries again in a real browser.
_CHALLENGE = re.compile(rb"<title>\s*(just a moment|attention required|access denied|403 forbidden)", re.I)
_recent: dict[str, tuple[float, bytes, str]] = {}
_failed: dict[str, float] = {}  # addresses Apify couldn't read either: not paid for again for half an hour
_spent: list[float] = []  # when each page of the last hour was sent to Apify (APIFY_READER_PAGES_PER_HOUR)
_lock = threading.Lock()
# One crawler run at a time: the free plan's 8 GB is two browser runs, and the social post readers need some too.
_one_run = threading.Lock()
GATHER = 3.0  # seconds fetch_page waits for other blocked pages to share its run
_gather_lock = threading.Lock()
_waiting: dict[str, threading.Event] = {}
_gathering = [False]

Raw = tuple[bytes, str]  # (content, content type)


def configured() -> bool:
    from app.services import social_posts

    return get_settings().apify_reader_enabled and social_posts.configured()


def _key(url: str) -> str:
    return unquote(url or "").strip().rstrip("/").lower()


def _remembered(url: str) -> Raw | None:
    with _lock:
        hit = _recent.get(_key(url))
        if hit is None or time.monotonic() - hit[0] > REMEMBER:
            return None
        return hit[1], hit[2]


def remembered(url: str) -> Extracted | None:
    """A page Apify read in the last half hour, as an article (the web check opened it, then the draft stores it)."""
    raw = _remembered(url)
    return extract_response(raw[0], raw[1], url) if raw else None


def _remember(found: dict[str, Raw]) -> None:
    now = time.monotonic()
    with _lock:
        for url, (data, ctype) in found.items():
            _recent[_key(url)] = (now, data, ctype)
        for k in [k for k, (at, _, _) in _recent.items() if now - at > REMEMBER]:
            del _recent[k]


# (crawler, use the residential proxy group, memory in MB): cheap plain downloads first, then a real browser.
PASSES = (("cheerio", False, 1024), ("playwright:firefox", True, 4096))


def payload(urls: list[str], crawler: str = "cheerio", residential: bool = False) -> dict:
    group = get_settings().apify_reader_proxy.strip()
    proxy: dict = {"useApifyProxy": True}
    if residential and group:
        proxy["apifyProxyGroups"] = [group]
    return {
        "startUrls": [{"url": u} for u in urls],
        "crawlerType": crawler,
        "maxCrawlDepth": 0,  # only these addresses, never the links on them
        "maxCrawlPages": len(urls),
        "saveFiles": True,  # PDFs are kept in the run's storage for us to download
        "saveHtml": True,
        "saveMarkdown": False,
        "htmlTransformer": "none",
        "removeElementsCssSelector": "noscript",  # the whole page, as the app would download it (scripts too)
        "blockMedia": True,  # a browser doesn't need the pictures (residential traffic is paid by the byte)
        "proxyConfiguration": proxy,
        "maxRequestRetries": 2,
    }


def _download(http: httpx.Client, url: str) -> bytes | None:
    try:
        with http.stream("GET", url, timeout=httpx.Timeout(60.0, connect=15.0)) as r:
            if r.status_code >= 400:
                return None
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_PDF_BYTES:
                    return None
            return bytes(data)
    except httpx.HTTPError as e:
        log.info("Couldn't download %s from Apify storage: %s", url, e)
        return None


def _raw(http: httpx.Client, item: dict) -> Raw | None:
    crawl = item.get("crawl") or {}
    status = crawl.get("httpStatusCode")
    if status and status >= 400:
        return None
    ctype = crawl.get("contentType") or ""
    if item.get("fileUrl"):
        data = _download(http, item["fileUrl"])
        return (data, ctype or "application/octet-stream") if data else None
    html = (item.get("html") or "").encode("utf-8")
    if len(html) < 200 or _CHALLENGE.search(html[:3000]):
        return None
    return html, "text/html; charset=utf-8"


def _run(http: httpx.Client, urls: list[str], crawler: str, residential: bool, memory: int) -> dict[str, Raw]:
    from app.services import social_posts

    items = social_posts.run_actor(http, get_settings().apify_reader_actor, payload(urls, crawler, residential),
                                   max_items=len(urls), timeout_secs=RUN_TIMEOUT, memory_mb=memory)
    wanted = {_key(u): u for u in urls}
    out: dict[str, Raw] = {}
    for item in items:
        crawl = item.get("crawl") or {}
        url = next((wanted[k] for k in (_key(item.get("url")), _key(crawl.get("loadedUrl")), _key(crawl.get("referrerUrl")))
                    if k in wanted), None)
        if url is None or url in out:
            continue
        raw = _raw(http, item)
        if raw is not None:
            out[url] = raw
    return out


def _within_budget(urls: list[str]) -> list[str]:
    """The addresses this hour's page budget still allows (APIFY_READER_PAGES_PER_HOUR; 0 = no limit), counted."""
    limit = get_settings().apify_reader_pages_per_hour
    now = time.monotonic()
    with _lock:
        while _spent and now - _spent[0] > 3600:
            _spent.pop(0)
        allowed = urls if limit <= 0 else urls[: max(0, limit - len(_spent))]
        _spent.extend([now] * len(allowed))
    return allowed


def _fetch_run(urls: list[str]) -> tuple[dict[str, Raw], str | None]:
    """Both passes for at most one run's worth of addresses (not cached, within budget)."""
    from app.services import social_posts

    error = None
    tokens = list(social_posts.tokens())
    got: dict[str, Raw] = {}
    for crawler, residential, memory in PASSES:
        todo = [u for u in urls if u not in got]
        if not todo:
            break
        while tokens:
            try:
                with _one_run, social_posts._apify(tokens[0]) as http:
                    got.update(_run(http, todo, crawler, residential, memory))
                error = None
                break
            except social_posts.TokenUnusable as e:  # refused or used up: the next token, for this pass and the rest
                error = str(e)
                tokens.pop(0)
            except social_posts.SocialError as e:
                log.info("Apify (%s) couldn't read %s: %s", crawler, todo, e)
                error = str(e)
                break
        else:
            error = error or "No Apify token could run the reader."
            break
    _remember(got)
    with _lock:
        now = time.monotonic()
        for u in urls:
            if u not in got:
                _failed[_key(u)] = now
    return got, error


def fetch(urls: list[str], per_run: int = MAX_URLS) -> tuple[dict[str, Raw], str | None]:
    """({address: (content, content type)}, error) for pages and files that refuse the app. Addresses Apify couldn't
    read either are missing. Tokens are tried in turn, like every Apify call: one refused or out of credit hands over
    to the next. Pages read in the last half hour aren't paid for again, nor tried again when Apify failed on them."""
    urls = list(dict.fromkeys(u for u in urls if u))
    out: dict[str, Raw] = {u: raw for u in urls if (raw := _remembered(u)) is not None}
    now = time.monotonic()
    with _lock:
        failed = {u for u in urls if u not in out and now - _failed.get(_key(u), -REMEMBER - 1) <= REMEMBER}
    todo = [u for u in urls if u not in out and u not in failed]
    if not todo:
        return out, ("Apify couldn't read it a few minutes ago either." if failed else None)
    if not configured():
        return out, "Reading through Apify is off (APIFY_READER_ENABLED, APIFY_TOKEN)."
    allowed = _within_budget(todo)
    error = None if len(allowed) == len(todo) else (
        f"This hour's limit of pages read through Apify is used up (APIFY_READER_PAGES_PER_HOUR = "
        f"{get_settings().apify_reader_pages_per_hour}).")
    for i in range(0, len(allowed), max(1, per_run)):
        got, err = _fetch_run(allowed[i:i + per_run])
        out.update(got)
        error = error or err
    log.info("Apify read %d of %d blocked page(s)", len(out), len(urls))
    if len(out) < len(urls):
        return out, error or "Apify couldn't read it either."
    return out, None


def fetch_page(url: str) -> Raw | None:
    """One page or file that refused the app, through Apify (fetch/http.polite_get's fallback). Pages asked for
    within a few seconds of each other (a scan reads six feeds at once) share one crawler run."""
    raw = _remembered(url)
    if raw is not None:
        return raw
    with _gather_lock:
        _waiting[url] = _waiting.get(url) or threading.Event()
        done = _waiting[url]
        lead = not _gathering[0]
        _gathering[0] = True
    if lead:
        time.sleep(GATHER)
        with _gather_lock:
            batch = dict(_waiting)
            _waiting.clear()
            _gathering[0] = False
        try:
            for i in range(0, len(batch), MAX_URLS):
                fetch(list(batch)[i:i + MAX_URLS])
        finally:
            for event in batch.values():
                event.set()
    else:
        done.wait(RUN_TIMEOUT * 2 + 60)
    return _remembered(url)


def read(urls: list[str], per_run: int = MAX_URLS) -> tuple[dict[str, Extracted], str | None]:
    """({address: the article read from it}, error): like fetch, then read as an article or PDF document."""
    raw, error = fetch(urls, per_run)
    out: dict[str, Extracted] = {}
    for url, (data, ctype) in raw.items():
        doc = extract_response(data, ctype, url)
        if doc is not None:
            out[url] = doc
    wanted = len(set(u for u in urls if u))
    return out, ((error or "Apify read the page, but it had no article text.") if len(out) < wanted else None)
