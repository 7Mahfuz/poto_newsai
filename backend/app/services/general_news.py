"""General News: regional news websites (DC, Maryland, Virginia, Pennsylvania), a second stream beside Potomac24.

The outlets are in data/general_news_sources.json: free websites only (no social media, no news aggregators),
each feed checked on 2026-12-11 with our own fetcher (robots.txt respected), with at least one article page read
in full. 40 outlets: DC 8, MD 11, VA 12, PA 9. Sites that refuse our requests (e.g. Maryland Matters, Virginia
Mercury, Capital-Star, bizjournals, Technical.ly) or are paywalled were left out. The hourly run reads them after the Potomac24
list (daily_desk.step_scan_general), keeps each new story once on the General Daily Desk, and writes drafts for
the freshest ones, capped per run (settings.general_max_drafts_per_run) so Potomac24 drafts always go first.
Drafts land in General News Review, filtered by state.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

STREAM = "general"
P24 = "p24"
STREAMS = (P24, STREAM)
REGIONS = {"DC": "Washington, DC", "MD": "Maryland", "VA": "Virginia", "PA": "Pennsylvania"}
BUNDLED = Path(__file__).resolve().parent.parent / "data" / "general_news_sources.json"


@lru_cache(maxsize=1)
def outlets() -> list[dict]:
    """The bundled outlets: {"id", "name", "region", "url", "type", "feed"}. Missing file = no outlets."""
    if not BUNDLED.exists():
        return []
    rows = json.loads(BUNDLED.read_text(encoding="utf-8"))
    return [r for r in rows if r.get("id") and r.get("name") and r.get("region") in REGIONS and r.get("feed")]


def organizations() -> list[dict]:
    """The outlets in the shape potomac24_scan.scan() reads (one news feed each)."""
    return [
        {
            "id": f"general-{o['id']}",
            "name": o["name"],
            "region": o["region"],
            "feeds": [{
                "id": f"general-{o['id']}-0",
                "label": "News",
                "channel": "news",
                "type": o.get("type") or "rss",
                # "website": the fetcher finds the feed from the homepage each time (the found feed is in "feed")
                "url": o["url"] if o.get("type") == "website" else o["feed"],
                "category": "General",
            }],
        }
        for o in outlets()
    ]


# Not stories: wire round-ups some outlets mix into their feeds ("AP Top News at 1:03 p.m. EST"); the wire pages
# are also blocked to us by the outlet's robots.txt (e.g. the Inquirer's /wires/).
_WIRE_URL = re.compile(r"/wires?/", re.I)
_WIRE_TITLE = re.compile(r"^AP (Top|Headlines|News)\b.*\bat \d{1,2}:\d{2}", re.I)


def is_story(item: dict) -> bool:
    return not (_WIRE_URL.search(item.get("url") or "") or _WIRE_TITLE.search(item.get("title") or ""))


def regions_by_org() -> dict[str, str]:
    return {org["id"]: org["region"] for org in organizations()}


def region_counts() -> dict[str, int]:
    out = {r: 0 for r in REGIONS}
    for o in outlets():
        out[o["region"]] += 1
    return out
