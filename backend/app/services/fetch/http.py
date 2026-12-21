"""Polite, safe HTTP: shared client, robots.txt checks, a minimum delay between hits to one domain, and
a guard that stops feed-supplied URLs from reaching private networks (SSRF)."""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings

_settings = get_settings()
_lock = threading.Lock()  # guards every module-level dict below
_robots_cache: dict[str, tuple[float, RobotFileParser | None]] = {}
_last_hit: dict[str, float] = {}
_timeouts: dict[str, int] = {}
PER_DOMAIN_DELAY = 1.5  # seconds between requests to the same host
ROBOTS_TTL = 6 * 3600  # re-read robots.txt this often (long-running API process)
BREAKER_LIMIT = 2  # consecutive timeouts before a host is skipped for the rest of the run
REFUSED = {401, 403, 429}


class Blocked(Exception):
    """robots.txt disallows this URL, the site refuses automated requests, or the URL is not allowed."""


class NotAllowed(Blocked):
    """Not an http(s) address, or one on a private network: never read, not even through Apify."""


BOT_BLOCK_HINT = (
    "The site did not respond to automated requests (it likely blocks bots). "
    "Add the site's official RSS feed URL instead."
)


def is_public_http_url(url: str) -> bool:
    """True for http(s) URLs with a host name. Used to drop junk links from feeds and sitemaps."""
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.hostname)


def check_url_allowed(url: str) -> None:
    """Refuse non-http(s) URLs and hosts that resolve to private, loopback, link-local or reserved
    addresses. Feeds are third-party content: without this, a malicious feed item could make the
    server fetch e.g. http://169.254.169.254/ (cloud metadata) or internal services."""
    if not is_public_http_url(url):
        raise NotAllowed(f"Only http(s) URLs can be fetched: {url[:200]}")
    if _settings.allow_private_fetch:
        return
    host = urlparse(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return  # unresolvable: let the HTTP client report the DNS error normally
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise NotAllowed(f"{host} resolves to a private or reserved address; refusing to fetch it")


def _guard_request(request: httpx.Request) -> None:
    # Runs for the first request and for every redirect hop.
    check_url_allowed(str(request.url))


def client() -> httpx.Client:
    return httpx.Client(
        headers={
            "User-Agent": _settings.http_user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=httpx.Timeout(12.0, connect=8.0),
        follow_redirects=True,
        max_redirects=5,
        event_hooks={"request": [_guard_request]},
    )


def _bump_timeouts(host: str) -> None:
    with _lock:
        _timeouts[host] = _timeouts.get(host, 0) + 1


def _robots_for(url: str, http: httpx.Client) -> RobotFileParser | None:
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"
    now = time.monotonic()
    with _lock:
        cached = _robots_cache.get(base)
    if cached and now - cached[0] < ROBOTS_TTL:
        return cached[1]
    rp: RobotFileParser | None = RobotFileParser()
    try:
        r = http.get(f"{base}/robots.txt", timeout=6)
        if r.status_code >= 400:
            rp = None  # no robots.txt -> allowed (RFC 9309: 4xx means "no rules")
        else:
            rp.parse(r.text.splitlines())
    except httpx.TimeoutException:
        _bump_timeouts(parts.netloc)
        rp = None
    except (httpx.HTTPError, Blocked):
        rp = None
    with _lock:
        _robots_cache[base] = (now, rp)
    return rp


def allowed(url: str, http: httpx.Client) -> bool:
    rp = _robots_for(url, http)
    return True if rp is None else rp.can_fetch(_settings.robots_agent, url)


def _pace(url: str) -> None:
    host = urlparse(url).netloc
    with _lock:
        wait = PER_DOMAIN_DELAY - (time.monotonic() - _last_hit.get(host, 0))
        _last_hit[host] = time.monotonic() + max(0, wait)
    if wait > 0:
        time.sleep(wait)


def reset_breakers() -> None:
    with _lock:
        _timeouts.clear()


def polite_get(http: httpx.Client, url: str, headers: dict | None = None, apify: bool = False) -> httpx.Response:
    """GET with robots.txt, pacing and the private-network guard. apify=True: a page or file the site refuses to the
    app (bot block, robots.txt) is read through Apify instead (fetch/apify_reader.py, about a minute) and returned as
    if the app had downloaded it. Only for web pages and documents: feeds, sitemaps and JSON can't be read that way."""
    try:
        return _direct_get(http, url, headers)
    except NotAllowed:
        raise
    except Blocked as e:
        if not apify:
            raise
        from app.services.fetch import apify_reader

        if not apify_reader.configured():
            raise
        raw = apify_reader.fetch_page(url)
        if raw is None:
            raise Blocked(f"{e} Reading it through Apify didn't work either.") from e
        content, ctype = raw
        return httpx.Response(200, content=content, headers={"content-type": ctype}, request=httpx.Request("GET", url))


def _is_challenge(r: httpx.Response) -> bool:
    """Cloudflare's "checking your browser" answer (sometimes HTTP 503, not 403)."""
    return r.status_code == 503 and r.headers.get("cf-mitigated", "").lower() == "challenge"


def _direct_get(http: httpx.Client, url: str, headers: dict | None = None) -> httpx.Response:
    check_url_allowed(url)
    host = urlparse(url).netloc
    with _lock:
        tripped = _timeouts.get(host, 0) >= BREAKER_LIMIT
    if tripped:
        raise Blocked(f"{host} skipped for this run after repeated timeouts. {BOT_BLOCK_HINT}")
    if not allowed(url, http):
        raise Blocked(f"robots.txt disallows {url}")
    _pace(url)
    try:
        r = http.get(url, headers=headers or {})
    except httpx.TimeoutException:
        _bump_timeouts(host)
        raise
    if r.status_code in REFUSED or _is_challenge(r):
        _bump_timeouts(host)
        raise Blocked(f"{host} refused the request (HTTP {r.status_code}). {BOT_BLOCK_HINT}")
    with _lock:
        _timeouts[host] = 0
    return r
