"""Latest uploads of a YouTube channel through the YouTube Data API v3 (needs YOUTUBE_API_KEY).

youtube.com's robots.txt blocks feed readers, so the public channel RSS is off limits; the Data API is the
sanctioned route. Each read costs 2 quota units (channel lookup, cached, plus one playlist page) out of the
free 10,000 a day.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import unquote, urlparse

import httpx

from app.config import get_settings
from app.services.fetch.rss import FeedItem

API = "https://www.googleapis.com/youtube/v3"
_uploads_cache: dict[str, str] = {}  # channel URL -> uploads playlist id


class YouTubeError(Exception):
    pass


def enabled() -> bool:
    return bool(get_settings().youtube_api_key)


def channel_query(url: str) -> dict[str, str]:
    """API parameters that identify the channel in a youtube.com URL."""
    p = urlparse(url)
    if not (p.hostname or "").lower().endswith("youtube.com"):
        raise YouTubeError("Not a youtube.com channel URL")
    parts = [unquote(s) for s in p.path.split("/") if s]
    if not parts:
        raise YouTubeError("The URL has no channel in it")
    if parts[0] == "channel" and len(parts) > 1:
        return {"id": parts[1]}
    if parts[0] == "user" and len(parts) > 1:
        return {"forUsername": parts[1]}
    if parts[0].startswith("@"):
        return {"forHandle": parts[0]}
    if parts[0] == "c" and len(parts) > 1:  # legacy custom URL: usually the same as the handle
        return {"forHandle": "@" + parts[1]}
    return {"forHandle": "@" + parts[0]}


def _get(http: httpx.Client, path: str, params: dict) -> dict:
    r = http.get(f"{API}/{path}", params={**params, "key": get_settings().youtube_api_key}, timeout=15)
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        raise YouTubeError(f"YouTube API {r.status_code}: {msg}")
    return r.json()


def latest(url: str, http: httpx.Client, limit: int) -> list[FeedItem]:
    if not enabled():
        raise YouTubeError("YOUTUBE_API_KEY is not set on the server")
    uploads = _uploads_cache.get(url)
    if not uploads:
        data = _get(http, "channels", {"part": "contentDetails", **channel_query(url)})
        if not data.get("items"):
            raise YouTubeError("YouTube found no channel at that URL")
        uploads = data["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        _uploads_cache[url] = uploads
    data = _get(http, "playlistItems", {"part": "snippet", "playlistId": uploads, "maxResults": max(1, min(limit, 50))})
    items = []
    for it in data.get("items", []):
        sn = it.get("snippet") or {}
        vid = (sn.get("resourceId") or {}).get("videoId")
        if not vid or sn.get("title") in ("Private video", "Deleted video"):
            continue
        thumbs = sn.get("thumbnails") or {}
        thumb = next((thumbs[k]["url"] for k in ("maxres", "standard", "high", "medium", "default") if k in thumbs), None)
        published = sn.get("publishedAt")
        items.append(FeedItem(
            url=f"https://www.youtube.com/watch?v={vid}",
            title=sn.get("title") or "Untitled video",
            summary=(sn.get("description") or "").strip() or None,
            author=sn.get("channelTitle"),
            published_at=datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None,
            image_url=thumb,
        ))
    return items
