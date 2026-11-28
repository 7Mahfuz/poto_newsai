"""Scan a list of feeds (the Potomac24 organizations, or saved/public sources) for their latest items, saving nothing.

Feeds are read in parallel with the same fetchers the pipeline uses (RSS, discovered RSS, sitemap,
wp-json, event pages, page scraping), so what a scan shows is what the pipeline would collect.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from app.services.fetch.http import reset_breakers
from app.services.sources import fetch_source

PER_FEED_LIMIT = 20
WORKERS = 6  # per-host pacing in fetch.http still spaces out hits to one site (e.g. Bing News)


def _event_start(extra: dict) -> datetime | None:
    raw = (extra or {}).get("event_start")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _scan_feed(org: dict, feed: dict) -> tuple[dict, list[dict]]:
    report = {
        "feed_id": feed["id"],
        "org_id": org["id"],
        "org_name": org["name"],
        "label": feed["label"],
        "channel": feed.get("channel"),
        "type": feed["type"],
        "url": feed["url"],
        "added": bool(feed.get("added")),
        "ok": False,
        "count": 0,
        "method": None,
        "error": None,
    }
    try:
        res = fetch_source(type=feed["type"], url=feed["url"], limit=PER_FEED_LIMIT, selectors=feed.get("selectors"))
    except Exception as e:  # noqa: BLE001 - one broken feed must not sink the scan
        report["error"] = f"{type(e).__name__}: {e}"[:300]
        return report, []
    report["method"] = res.method
    items = []
    for i in res.items:
        items.append({
            "url": i.url,
            "title": i.title,
            "summary": (i.summary or "")[:400] or None,
            "published_at": i.published_at,
            "event_start": _event_start(i.extra),
            "image_url": i.image_url,
            "org_id": org["id"],
            "org_name": org["name"],
            "feed_id": feed["id"],
            "feed_label": feed["label"],
            "feed_url": feed["url"],
            "category": feed.get("category") or "General",
            "channel": feed.get("channel"),
        })
    report["ok"] = bool(items)
    report["count"] = len(items)
    if not items:
        report["error"] = "The feed answered but had no items."
    return report, items


def scan(organizations: list[dict], org_ids: set[str] | None = None) -> dict:
    """Return {scanned_at, items, events, feeds}: news newest first, upcoming events soonest first."""
    jobs = [(o, f) for o in organizations if org_ids is None or o["id"] in org_ids for f in o["feeds"]]
    reset_breakers()  # a host that timed out in an earlier request gets a fresh chance
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(lambda job: _scan_feed(*job), jobs))

    now = datetime.now(timezone.utc)
    seen: set[str] = set()
    news, events = [], []
    for _, items in results:
        for item in items:
            key = item["url"].rstrip("/")
            if key in seen:  # the same article from an org's own feed and its Bing mentions feed
                continue
            seen.add(key)
            start = item["event_start"]
            (events if start and start >= now else news).append(item)

    oldest = datetime.min.replace(tzinfo=timezone.utc)
    news.sort(key=lambda i: i["published_at"] or i["event_start"] or oldest, reverse=True)
    events.sort(key=lambda i: i["event_start"])
    return {"scanned_at": now, "items": news, "events": events, "feeds": [r for r, _ in results]}
