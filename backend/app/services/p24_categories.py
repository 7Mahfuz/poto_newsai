"""The sections (categories) of potomac24.com, so drafts are filed where the site will publish them.

Read live from the site's WordPress API (cached ten minutes by the magazine reader). The last list that was read
is kept in app_settings, and a snapshot taken 2026-12-09 is the fallback, so a firewall hiccup never leaves the
editor without a dropdown.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models import AppSetting

log = logging.getLogger(__name__)

SETTING_KEY = "p24_categories"
MAX_PER_ARTICLE = 3

# (id, name, parent id) from https://potomac24.com/wp-json/wp/v2/categories on 2026-12-09. Layout slots (Lead,
# Highlights), "Uncategorized" and "Editors Pick" (an editor's call, not a topic) are left out.
SNAPSHOT: list[tuple[int, str, int]] = [
    (175, "Business", 0),
    (132, "Chambers & Commerce", 175),
    (180, "Markets & Economy", 175),
    (138, "Real Estate", 175),
    (139, "Small & Minority Business", 175),
    (133, "Campus360", 0),
    (158, "Campus Incubators & Labs", 133),
    (136, "Campus Innovation", 133),
    (163, "Community College", 133),
    (160, "Competitions & Hackathons", 133),
    (159, "Innovation Grants & Funding", 133),
    (162, "Private University", 133),
    (161, "Public University", 133),
    (157, "Student Entrepreneurship", 133),
    (125, "Community News", 0),
    (149, "Maryland News", 125),
    (152, "Pennsylvania News", 125),
    (150, "Virginia News", 125),
    (153, "Washington, D.C. News", 125),
    (151, "West Virginia News", 125),
    (135, "Ecosystem Connect", 0),
    (128, "Editorial & Opinion", 0),
    (179, "Entrepreneurship", 0),
    (129, "Events & Opportunities", 0),
    (229, "Events", 129),
    (156, "Funding", 129),
    (154, "Pitch Competitions", 129),
    (155, "Workshop & Webinars", 129),
    (134, "Global News", 0),
    (127, "Health", 0),
    (126, "Lifestyle", 0),
    (164, "Arts & Culture", 126),
    (165, "Food", 126),
    (131, "Travel", 126),
    (168, "Space Ventures", 0),
    (169, "Spotlight", 0),
    (177, "Global", 169),
    (176, "National", 169),
    (178, "Organization", 169),
    (137, "Success Stories", 0),
    (130, "Tech – AI", 0),
    (228, "Video", 0),
]

# The category each desk section starts in when the AI's answer doesn't settle it.
SECTION_DEFAULT = {"news": "Community News", "events": "Events", "funding": "Funding"}
# Categories that say which desk section a story belongs to.
SECTION_OF = {
    "Events": "events", "Workshop & Webinars": "events", "Pitch Competitions": "events",
    "Competitions & Hackathons": "events",
    "Funding": "funding", "Innovation Grants & Funding": "funding",
}


def _shape(rows: list[tuple[int, str, int]]) -> list[dict]:
    names = {cid: name for cid, name, _ in rows}
    return [{"id": cid, "name": name, "parent": names.get(parent)} for cid, name, parent in rows]


def snapshot() -> list[dict]:
    return _shape(SNAPSHOT)


def load(db: Session, *, live: bool = True) -> tuple[list[dict], str]:
    """(categories, where they came from: "site" | "saved" | "snapshot"). Each is {id, name, parent}."""
    if live:
        try:
            from app.services import magazine

            from_site = magazine.taxonomy()["categories"]
            rows = [(c["id"], c["name"], c["parent"]) for c in from_site if not c.get("special") and c["name"]]
            if rows:
                cats = _shape(rows)
                _remember(db, cats)
                return cats, "site"
        except Exception as e:  # noqa: BLE001 - the site may be unreachable from this server: fall back
            log.info("potomac24.com categories unavailable (%s); using the saved list", e)
    row = db.get(AppSetting, SETTING_KEY)
    if row and isinstance(row.value, list) and row.value:
        return list(row.value), "saved"
    return snapshot(), "snapshot"


def _remember(db: Session, cats: list[dict]) -> None:
    row = db.get(AppSetting, SETTING_KEY)
    if row is None:
        db.add(AppSetting(key=SETTING_KEY, value=cats))
    elif row.value != cats:
        row.value = cats
        flag_modified(row, "value")
    else:
        return
    db.commit()


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))


def normalize(names: list | None, cats: list[dict]) -> list[str]:
    """Keep only names that are real categories (matched loosely: "Tech - AI", "tech & ai"), in order, no repeats."""
    by_key = {_key(c["name"]): c["name"] for c in cats}
    out: list[str] = []
    for n in names or []:
        if not isinstance(n, str):
            continue
        hit = by_key.get(_key(n))
        if hit and hit not in out:
            out.append(hit)
    # "Lifestyle" adds nothing next to its own sub-category "Food": keep the more precise one.
    parents = {c["parent"] for c in cats if c.get("parent") and c["name"] in out}
    return [n for n in out if n not in parents][:MAX_PER_ARTICLE]


def section_for(categories: list[str]) -> str | None:
    """The desk section the categories point to (events / funding), if any."""
    for c in categories:
        if c in SECTION_OF:
            return SECTION_OF[c]
    return None


def prompt_list(cats: list[dict]) -> str:
    """The category list for the AI, children under their parent: "Community News > Maryland News"."""
    return "\n".join(f"- {c['parent']} > {c['name']}" if c.get("parent") else f"- {c['name']}" for c in cats)
