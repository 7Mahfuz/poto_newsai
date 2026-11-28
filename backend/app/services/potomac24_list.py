"""The Potomac24 organization list, kept in the database so editors can change it in the app.

Stored as one JSON document in app_settings (16-ish organizations; a table would add nothing yet). Until
someone edits it, the bundled file app/data/potomac24_sources.json is the list.

Alongside it, "feed health" records what every feed returned the last time it was scanned or re-checked,
so the source list can show which feeds are producing news right now.
"""

from __future__ import annotations

import copy
import io
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models import AppSetting

LIST_KEY = "potomac24_list"
HEALTH_KEY = "potomac24_feed_health"
BUNDLED = Path(__file__).resolve().parent.parent / "data" / "potomac24_sources.json"

LINK_KINDS = ("website", "linkedin", "facebook", "youtube", "events")
STATUSES = ("ready", "partial", "unusable", "blocked", "manual")
# A feed that fails this many re-checks in a row stops counting as working (one bad hour isn't enough).
FAIL_STREAK_BLOCKED = 2


# ---- Load / save ---------------------------------------------------------------------------------
def _bundled() -> dict:
    return json.loads(BUNDLED.read_text(encoding="utf-8"))


def load(db: Session) -> dict:
    """The current list (a fresh copy, safe to modify)."""
    row = db.get(AppSetting, LIST_KEY)
    return copy.deepcopy(row.value) if row and isinstance(row.value, dict) else _bundled()


def is_edited(db: Session) -> bool:
    return db.get(AppSetting, LIST_KEY) is not None


def save(db: Session, data: dict) -> None:
    _put(db, LIST_KEY, data)


def reset(db: Session) -> None:
    """Go back to the bundled file (drops in-app edits and imports)."""
    if row := db.get(AppSetting, LIST_KEY):
        db.delete(row)
        db.commit()


def _put(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
        flag_modified(row, "value")
    db.commit()


# ---- Feed health ---------------------------------------------------------------------------------
def health(db: Session) -> dict[str, dict]:
    row = db.get(AppSetting, HEALTH_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def record_scan(db: Session, feed_reports: list[dict], when: datetime | None = None) -> dict[str, dict]:
    """Remember what each scanned feed returned. Keyed by feed URL, so it survives list edits."""
    when = when or datetime.now(timezone.utc)
    state = health(db)
    for r in feed_reports:
        key = _norm(r["url"])
        prev = state.get(key) or {}
        state[key] = {
            "ok": bool(r.get("ok")),
            "count": int(r.get("count") or 0),
            "error": r.get("error"),
            "method": r.get("method"),
            "checked_at": when.isoformat(),
            "fail_streak": 0 if r.get("ok") else int(prev.get("fail_streak") or 0) + 1,
            "last_ok_at": when.isoformat() if r.get("ok") else prev.get("last_ok_at"),
        }
    _put(db, HEALTH_KEY, state)
    return state


def apply_recheck(data: dict, state: dict[str, dict], today: date | None = None) -> list[dict]:
    """Update each organization's status from fresh feed health. Returns what changed.

    Only organizations with feeds are touched: "manual" (social only) and hand-set notes stay as they are.
    An organization is ready when a ready-quality feed works, partial when only weaker feeds work, and
    blocked when every feed has failed FAIL_STREAK_BLOCKED checks in a row.
    """
    changes = []
    for org in data["organizations"]:
        feeds = org.get("feeds") or []
        if not feeds or org.get("status") == "manual":
            continue
        h = [state.get(_norm(f["url"])) for f in feeds]
        if any(x is None for x in h):
            continue  # not every feed was checked: don't guess
        working = [f for f, x in zip(feeds, h) if x["ok"]]
        if any(f.get("quality") == "ready" for f in working):
            new = "ready"
        elif working:
            new = "partial"
        elif all(x["fail_streak"] >= FAIL_STREAK_BLOCKED for x in h):
            new = "blocked"
        else:
            continue
        if new != org["status"]:
            changes.append({"org_id": org["id"], "name": org["name"], "from": org["status"], "to": new})
            org["status"] = new
    data["checked_on"] = (today or date.today()).isoformat()
    return changes


# ---- Editing -------------------------------------------------------------------------------------
def slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


def mentions_feed(org_id: str, name: str, n: int = 0) -> dict:
    q = quote_plus(f'"{name}" Maryland')
    return {
        "id": f"{org_id}-mentions-{n}",
        "channel": "mentions",
        "label": f'News mentions: "{name}" Maryland',
        "type": "rss",
        "url": f"https://www.bing.com/news/search?q={q}&format=rss",
        "category": "Business",
        "quality": "partial",
        "note": "Added automatically. Test it: name matches can include unrelated news.",
    }


def website_feed(org_id: str, url: str, n: int) -> dict:
    return {
        "id": f"{org_id}-news-{n}",
        "channel": "news",
        "label": "Own website (auto-detected feed)",
        "type": "website",
        "url": url,
        "category": "Business",
        "quality": "partial",
        "note": "Added automatically. NewsAI looks for the site's RSS feed or news page; test it before following.",
    }


def new_org(
    name: str,
    org_type: str,
    links: dict,
    taken: set[str],
    note: str | None = None,
    *,
    group: str = "core",
    coverage_url: str | None = None,
) -> dict:
    """A new organization with starter feeds: its website (if any) and Bing News mentions."""
    oid = slug(name, taken)
    links = {k: v for k, v in links.items() if k in LINK_KINDS and v}
    feeds = []
    if links.get("website"):
        feeds.append(website_feed(oid, links["website"], 0))
    feeds.append(mentions_feed(oid, name, len(feeds)))
    org = {
        "id": oid,
        "name": name,
        "org_type": org_type or ("Company" if group == "companies" else "Organization"),
        "group": group,
        "links": links,
        "status": "partial",  # every new organization has at least its mentions feed; the re-check settles it
        "note": note or "Added in NewsAI. Not checked yet: run a re-check or test its feeds.",
        "capabilities": _unchecked_caps(links),
        "feeds": feeds,
    }
    if coverage_url:
        org["coverage_url"] = coverage_url
    return org


def _unchecked_caps(links: dict) -> dict:
    caps = {}
    for ch, link in (("website", "website"), ("news", "website"), ("events", "events")):
        caps[ch] = {"level": "partial", "note": "Not checked yet."} if links.get(link) else {"level": "none", "note": "No link in the list."}
    caps["mentions"] = {"level": "partial", "note": "Not checked yet."}
    return caps


# ---- Spreadsheet import --------------------------------------------------------------------------
_HEADER_ALIASES = {
    "name": "name",
    "types": "org_type",
    "type": "org_type",
    "website": "website",
    "linkedin": "linkedin",
    "linkdin": "linkedin",
    "facebook": "facebook",
    "youtube": "youtube",
    "event page": "events",
    "events": "events",
    "event": "events",
    # The covered-companies outreach sheet
    "company / organization": "name",
    "company": "name",
    "organization": "name",
    "potomac24 coverage link": "coverage",
}
# Headers that carry a date or note after a fixed start ("Accurate website — verified 26 Nov 2026").
_HEADER_PREFIXES = {
    "accurate website": "website",
    "verified website": "website",
}

GROUPS = ("core", "companies")


def _header_field(value) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    if text in _HEADER_ALIASES:
        return _HEADER_ALIASES[text]
    return next((f for p, f in _HEADER_PREFIXES.items() if text.startswith(p)), None)


def sheet_group(rows: list[dict]) -> str:
    """The covered-companies sheet links each row to a Potomac24 story; the organization list doesn't."""
    return "companies" if any(r.get("coverage") for r in rows) else "core"


def parse_sheet(xlsx: bytes) -> list[dict]:
    """Rows from a Potomac24 spreadsheet: [{name, org_type, links: {...}, coverage?}].

    Reads both the organization list (Name, Types, Website, LinkedIn, …) and the covered-companies sheet
    (Company / organization, Accurate website, Potomac24 coverage link). Finds the header row (the one
    with a name column), then reads each link from the cell's hyperlink, or its text when the text itself
    is a URL ("Link" with no hyperlink, or "No official website found", is skipped).
    """
    from openpyxl import load_workbook  # only needed here

    try:
        wb = load_workbook(io.BytesIO(xlsx), data_only=True)
    except Exception as e:  # noqa: BLE001 - zip/xml errors from a file that isn't really .xlsx
        raise ValueError("That file couldn't be read as an Excel (.xlsx) spreadsheet.") from e
    ws = wb.worksheets[0]
    cols: dict[int, str] | None = None
    rows = []
    for row in ws.iter_rows():
        if cols is None:
            found = {c.column: _header_field(c.value) for c in row}
            found = {k: v for k, v in found.items() if v}
            if "name" in found.values():
                cols = found
            continue
        rec: dict = {"links": {}}
        for c in row:
            field = cols.get(c.column)
            if not field:
                continue
            if field in ("name", "org_type"):
                rec[field] = str(c.value).strip() if c.value is not None else ""
                continue
            url = (c.hyperlink.target if c.hyperlink else None) or (str(c.value).strip() if c.value else "")
            if not url.lower().startswith(("http://", "https://")):
                continue
            if field == "coverage":
                rec["coverage"] = url
            else:
                rec["links"][field] = url
        if rec.get("name"):
            rows.append(rec)
    if cols is None:
        raise ValueError('No header row found. The sheet needs a row with a "Name" column (plus Website, LinkedIn, …).')
    return rows


def merge_rows(data: dict, rows: list[dict], group: str = "core") -> dict:
    """Add new organizations from the sheet and fill in links for existing ones. Never deletes.

    New organizations join `group`; existing ones keep theirs (a company that is also on the main list
    stays on the main list)."""
    orgs = data["organizations"]
    by_name = {_name_key(o["name"]): o for o in orgs}
    by_host = {_host(o["links"].get("website")): o for o in orgs if o["links"].get("website")}
    added, updated, unchanged = [], [], []
    for r in rows:
        org = (
            by_name.get(_name_key(r["name"]))
            or by_host.get(_host(r["links"].get("website")))
            or _prefix_match(by_name, _name_key(r["name"]))
        )
        if org is None:
            note = (
                "A company Potomac24 has covered. Not checked yet: run a re-check or test its feeds."
                if group == "companies" else None
            )
            org = new_org(
                r["name"], r.get("org_type", ""), r["links"], {o["id"] for o in orgs}, note,
                group=group, coverage_url=r.get("coverage"),
            )
            orgs.append(org)
            by_name[_name_key(org["name"])] = org
            if org["links"].get("website"):
                by_host[_host(org["links"]["website"])] = org
            added.append(org["name"])
            continue
        if r.get("coverage") and not org.get("coverage_url"):
            org["coverage_url"] = r["coverage"]
        changed = False
        for k, v in r["links"].items():
            if org["links"].get(k):
                continue  # links already on the list may have been corrected by hand: only fill in gaps
            org["links"][k] = v
            changed = True
        if r.get("org_type") and not org.get("org_type"):
            org["org_type"], changed = r["org_type"], True
        (updated if changed else unchanged).append(org["name"])
    return {"added": added, "updated": updated, "unchanged": len(unchanged)}


def _prefix_match(by_name: dict[str, dict], key: str) -> dict | None:
    """"Montgomery County Economic Development Corporation-Maryland" is the "…Corporation" already listed.
    Only long names count, so "Unlock" never swallows "Unlock Health"."""
    if len(key) < 16:
        return None
    hits = [o for k, o in by_name.items() if len(k) >= 16 and (key.startswith(k) or k.startswith(key))]
    return hits[0] if len(hits) == 1 else None


def _name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _host(url: str | None) -> str | None:
    if not url:
        return None
    h = urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h or None


def _norm(url: str) -> str:
    return url.rstrip("/")
