"""Polite HTTP: shared client, robots.txt checks, and a minimum delay between hits to one domain."""

from __future__ import annotations

import threading
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings

_settings = get_settings()
_robots_cache: dict[str, RobotFileParser | None] = {}
_last_hit: dict[str, float] = {}
_lock = threading.Lock()
PER_DOMAIN_DELAY = 1.5  # seconds between requests to the same host


def client() -> httpx.Client:
    return httpx.Client(
        headers={
            "User-Agent": _settings.http_user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=httpx.Timeout(12.0, connect=8.0),
        follow_redirects=True,
    )


def _robots_for(url: str, http: httpx.Client) -> RobotFileParser | None:
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base in _robots_cache:
        return _robots_cache[base]
    rp: RobotFileParser | None = RobotFileParser()
    try:
        r = http.get(f"{base}/robots.txt", timeout=6)
        if r.status_code >= 400:
            rp = None  # no robots.txt -> allowed
        else:
            rp.parse(r.text.splitlines())
    except httpx.TimeoutException:
        _timeouts[parts.netloc] = _timeouts.get(parts.netloc, 0) + 1
        rp = None
    except httpx.HTTPError:
        rp = None
    _robots_cache[base] = rp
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


class Blocked(Exception):
    """robots.txt disallows this URL, or the site refuses automated requests."""


BOT_BLOCK_HINT = (
    "The site did not respond to automated requests (it likely blocks bots). "
    "Add the site's official RSS feed URL instead."
)


_timeouts: dict[str, int] = {}
BREAKER_LIMIT = 2  # consecutive timeouts before a host is skipped for the rest of the run


def reset_breakers() -> None:
    _timeouts.clear()


def polite_get(http: httpx.Client, url: str, headers: dict | None = None) -> httpx.Response:
    host = urlparse(url).netloc
    if _timeouts.get(host, 0) >= BREAKER_LIMIT:
        raise Blocked(f"{host} skipped for this run after repeated timeouts. {BOT_BLOCK_HINT}")
    if not allowed(url, http):
        raise Blocked(f"robots.txt disallows {url}")
    _pace(url)
    try:
        r = http.get(url, headers=headers or {})
    except httpx.TimeoutException:
        _timeouts[host] = _timeouts.get(host, 0) + 1
        raise
    if r.status_code in REFUSED:
        _timeouts[host] = _timeouts.get(host, 0) + 1
        raise Blocked(f"{host} refused the request (HTTP {r.status_code}). {BOT_BLOCK_HINT}")
    _timeouts[host] = 0
    return r


REFUSED = {401, 403, 429}
