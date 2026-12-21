import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import Source
from app.schemas import (
    OrgIn,
    OrgPatch,
    PreviewItem,
    ReadIn,
    ReadOut,
    ScanIn,
    ScanOut,
    SheetImportIn,
    SourceScanIn,
    SourceIn,
    SourceOut,
    SourcePatch,
    SourceTestIn,
    SourceTestOut,
)
from app.services import potomac24_list as p24
from app.services import potomac24_scan, scan_store
from app.services.extract import fetch_and_extract
from app.services.fetch import newsletter, youtube
from app.services.fetch.http import client
from app.services.sources import fetch_source

router = APIRouter(prefix="/api/sources", tags=["sources"], dependencies=[Depends(require_admin)])


@router.get("", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    # "manual" is the internal holder of submitted transcripts: nothing to fetch, edit or test.
    return db.scalars(select(Source).where(Source.type != "manual").order_by(Source.name)).all()


@router.post("", response_model=SourceOut, status_code=201)
def create_source(body: SourceIn, db: Session = Depends(get_db)):
    src = Source(**body.model_dump(mode="json"))
    db.add(src)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, "A source with this URL already exists") from e
    return src


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: int, body: SourcePatch, db: Session = Depends(get_db)):
    src = db.get(Source, source_id)
    if src is None or src.type == "manual":  # the internal transcript holder isn't editable
        _404()
    data = body.model_dump(mode="json", exclude_unset=True)
    if "url" in data or "type" in data:
        src.feed_url, src.etag, src.last_modified = None, None, None
    for k, v in data.items():
        setattr(src, k, v)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, "A source with this URL already exists") from e
    return src


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    src = db.get(Source, source_id)
    if src is None or src.type == "manual":  # the internal transcript holder isn't editable
        _404()
    db.delete(src)
    db.commit()


@router.post("/test", response_model=SourceTestOut)
def test_source(body: SourceTestIn):
    """Preview what a source would produce, without saving anything."""
    try:
        res = fetch_source(type=body.type, url=str(body.url), limit=8, selectors=body.selectors)
    except Exception as e:  # noqa: BLE001
        return SourceTestOut(ok=False, error=f"{type(e).__name__}: {e}"[:500])
    items = [
        PreviewItem(url=i.url, title=i.title, summary=(i.summary or "")[:280] or None, published_at=i.published_at, image_url=i.image_url)
        for i in res.items
    ]
    return SourceTestOut(
        ok=bool(items),
        method=res.method,
        feed_url=res.feed_url,
        feed_title=res.feed_title,
        items=items,
        error=None if items else "No articles found. Try the site's RSS URL or set a CSS link selector.",
    )


@router.get("/suggested")
def suggested_sources():
    """Starter list of free US feeds. URLs change over time, so always run Test before saving."""
    return [
        {"name": "NPR News", "type": "rss", "url": "https://feeds.npr.org/1001/rss.xml", "category": "US"},
        {"name": "NPR Politics", "type": "rss", "url": "https://feeds.npr.org/1014/rss.xml", "category": "Politics"},
        {"name": "PBS NewsHour", "type": "rss", "url": "https://www.pbs.org/newshour/feeds/rss/headlines", "category": "US"},
        {"name": "CBS News", "type": "rss", "url": "https://www.cbsnews.com/latest/rss/main", "category": "US"},
        {"name": "ABC News", "type": "rss", "url": "https://abcnews.go.com/abcnews/topstories", "category": "US"},
        {"name": "NBC News", "type": "rss", "url": "https://feeds.nbcnews.com/nbcnews/public/news", "category": "US"},
        {"name": "NYT Technology", "type": "rss", "url": "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml", "category": "Technology"},
        # Public-domain US federal / USAGM feeds (see Antigravity/Public_Domain_Feeds.md for image credit caveats)
        {"name": "DVIDS News", "type": "rss", "url": "https://www.dvidshub.net/rss/news", "category": "US"},
        {
            "name": "DoD News",
            "type": "rss",
            "url": "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945&max=10",
            "category": "US",
        },
        {"name": "ShareAmerica", "type": "rss", "url": "https://share.america.gov/feed/", "category": "US"},
        {"name": "VOA Top Stories", "type": "rss", "url": "https://www.voanews.com/api/", "category": "World"},
        {"name": "NASA News Releases", "type": "rss", "url": "https://www.nasa.gov/news-release/feed/", "category": "Science"},
        {
            "name": "NASA Image of the Day",
            "type": "rss",
            "url": "https://www.nasa.gov/rss/dyn/lg_image_of_the_day.rss",
            "category": "Science",
        },
        {"name": "NOAA News", "type": "rss", "url": "https://www.noaa.gov/rss.xml", "category": "Climate"},
        {"name": "SEC Press Releases", "type": "rss", "url": "https://www.sec.gov/news/pressreleases.rss", "category": "Business"},
        {"name": "The White House", "type": "website", "url": "https://www.whitehouse.gov/news/", "category": "Politics"},
        {"name": "Library of Congress Blog", "type": "rss", "url": "https://blogs.loc.gov/loc/feed/", "category": "General"},
        # Creative Commons / open-license web & WordPress feeds (check per-photo credits before publishing)
        {"name": "EFF Deeplinks", "type": "rss", "url": "https://www.eff.org/rss/updates.xml", "category": "Technology"},
        {"name": "Mongabay", "type": "rss", "url": "https://news.mongabay.com/feed/", "category": "Climate"},
        {"name": "Global Voices", "type": "rss", "url": "https://globalvoices.org/feed/", "category": "World"},
        {"name": "Creative Commons Blog", "type": "rss", "url": "https://creativecommons.org/feed/", "category": "General"},
        {"name": "Wikimedia Diff", "type": "rss", "url": "https://diff.wikimedia.org/feed/", "category": "Technology"},
    ]


def _load_potomac24(db: Session) -> dict:
    data = p24.load(db)
    added = {u.rstrip("/") for row in db.execute(select(Source.url, Source.feed_url)) for u in row if u}
    yt = youtube.enabled()
    nl = newsletter.enabled()
    for org in data["organizations"]:
        org.setdefault("group", "core")
        caps = org.setdefault("capabilities", {})
        if yt and org["links"].get("youtube") and not any(f["channel"] == "youtube" for f in org["feeds"]):
            org["feeds"].append({
                "id": f"{org['id']}-youtube", "channel": "youtube", "label": "YouTube channel (latest uploads)",
                "type": "youtube", "url": org["links"]["youtube"], "category": "Business", "quality": "ready",
                "note": "Read through the YouTube Data API.",
            })
            caps["youtube"] = {"level": "yes", "note": "Read through the YouTube Data API (YOUTUBE_API_KEY is set)."}
        senders = (org.get("newsletter_from") or "").strip()
        if nl and senders:
            first = newsletter.senders_from(senders, "")[0].rsplit("@", 1)[-1]
            org["feeds"].append({
                "id": f"{org['id']}-newsletter", "channel": "news", "label": "Newsletter emails",
                "type": "newsletter", "url": f"https://{first}/#newsletter", "selectors": {"from": senders},
                "category": "Business", "quality": "ready",
                "note": f"Emails from {senders} in the newsletter inbox.",
            })
        for channel, verdict in _SOCIAL_VERDICT.items():
            caps.setdefault(channel, verdict if org["links"].get(channel) else {"level": "none", "note": "No link in the sheet."})
        for feed in org["feeds"]:
            feed["added"] = feed["url"].rstrip("/") in added
    return data


@router.get("/potomac24")
def potomac24_sources(db: Session = Depends(get_db)):
    """The Potomac24 organization list, each feed marked if it is already a source, with its last scan result.

    Starts as the bundled JSON (from Assets/Source/*.xlsx); in-app edits and imports are saved to the database.
    """
    data = _load_potomac24(db)
    state = p24.health(db)
    for org in data["organizations"]:
        for feed in org["feeds"]:
            feed["health"] = state.get(feed["url"].rstrip("/"))
    data["edited"] = p24.is_edited(db)
    data["youtube_enabled"] = youtube.enabled()
    data["newsletter_enabled"] = newsletter.enabled()
    return data


@router.post("/potomac24/scan", response_model=ScanOut)
def scan_potomac24(body: ScanIn | None = None, db: Session = Depends(get_db)):
    """Fetch the latest items from every feed in the list (or the given organizations). Saves only feed health."""
    orgs = _load_potomac24(db)["organizations"]
    body = body or ScanIn()
    if body.org_ids:
        ids = set(body.org_ids)
    elif body.group == "all":
        ids = None
    else:
        ids = {o["id"] for o in orgs if o["group"] == body.group}
    result = potomac24_scan.scan(orgs, ids)
    p24.record_scan(db, result["feeds"], result["scanned_at"])
    return _keep(db, None if body.org_ids else f"potomac24:{body.group}", result)


@router.get("/potomac24/scan", response_model=ScanOut | None)
def saved_potomac24_scan(group: Literal["core", "companies", "all"] = "core", db: Session = Depends(get_db)):
    """The last scan of the list, as saved (null if it was never scanned). Reads no feeds."""
    return _saved(db, f"potomac24:{group}")


def _keep(db: Session, name: str | None, result: dict) -> dict:
    """Save a scan (when it covers a whole list) and mark the headlines that already have a draft."""
    out = ScanOut.model_validate(result).model_dump(mode="json")
    if name:
        scan_store.save(db, name, out)
    return scan_store.mark_written(db, out)


def _saved(db: Session, name: str) -> dict | None:
    saved = scan_store.load(db, name)
    return scan_store.mark_written(db, saved) if saved else None


@router.post("/potomac24/recheck")
def recheck_potomac24(db: Session = Depends(get_db)):
    """Test every feed now and update each organization's status (also runs weekly on a schedule)."""
    return recheck(db)


def recheck(db: Session) -> dict:
    data = p24.load(db)
    result = potomac24_scan.scan(_load_potomac24(db)["organizations"])
    state = p24.record_scan(db, result["feeds"], result["scanned_at"])
    changes = p24.apply_recheck(data, state)
    p24.save(db, data)
    feeds = result["feeds"]
    return {
        "checked_on": data["checked_on"],
        "feeds_ok": sum(1 for f in feeds if f["ok"]),
        "feeds_failed": sum(1 for f in feeds if not f["ok"]),
        "changes": changes,
    }


@router.post("/potomac24/orgs", status_code=201)
def create_org(body: OrgIn, db: Session = Depends(get_db)):
    data = p24.load(db)
    if any(o["name"].strip().lower() == body.name.strip().lower() for o in data["organizations"]):
        raise HTTPException(409, f'"{body.name}" is already on the list')
    links = {k: str(v) for k, v in body.links.model_dump().items() if v}
    org = p24.new_org(
        body.name.strip(), body.org_type.strip(), links, {o["id"] for o in data["organizations"]}, body.note, group=body.group
    )
    if body.newsletter_from and body.newsletter_from.strip():
        org["newsletter_from"] = body.newsletter_from.strip()
    data["organizations"].append(org)
    p24.save(db, data)
    return org


@router.patch("/potomac24/orgs/{org_id}")
def update_org(org_id: str, body: OrgPatch, db: Session = Depends(get_db)):
    data = p24.load(db)
    org = _find_org(data, org_id)
    patch = body.model_dump(exclude_unset=True)
    if "links" in patch:
        links = {k: str(v) for k, v in (body.links.model_dump() if body.links else {}).items() if v}
        old_site = org["links"].get("website")
        if links.get("website") and links["website"] != old_site:
            # Point the auto-detected website feed at the new address (hand-curated feeds are left alone).
            for f in org["feeds"]:
                if f["channel"] == "news" and f["type"] == "website" and f["url"] == old_site:
                    f["url"] = links["website"]
        org["links"] = links
    for k in ("name", "org_type", "note", "status", "group"):
        if patch.get(k) is not None:
            org[k] = patch[k].strip()
    if "newsletter_from" in patch:
        org["newsletter_from"] = (patch["newsletter_from"] or "").strip() or None
    p24.save(db, data)
    return org


@router.delete("/potomac24/orgs/{org_id}", status_code=204)
def delete_org(org_id: str, db: Session = Depends(get_db)):
    """Remove an organization from the list. Feeds already followed stay on the Sources page."""
    data = p24.load(db)
    data["organizations"].remove(_find_org(data, org_id))
    p24.save(db, data)


MAX_SHEET_BYTES = 5_000_000


@router.post("/potomac24/import")
def import_potomac24(body: SheetImportIn, db: Session = Depends(get_db)):
    """Merge a Potomac24 spreadsheet (.xlsx) into the list: new organizations are added, links updated."""
    if not body.filename.lower().endswith(".xlsx"):
        raise HTTPException(400, "Upload the spreadsheet as an Excel .xlsx file.")
    if len(body.data_base64) > MAX_SHEET_BYTES * 4 // 3 + 16:
        raise HTTPException(413, f"The file is larger than {MAX_SHEET_BYTES // 1_000_000} MB.")
    try:
        raw = base64.b64decode(body.data_base64.split(",", 1)[-1], validate=True)
    except (ValueError, binascii.Error) as e:
        raise HTTPException(400, "The file didn't upload correctly. Try again.") from e
    try:
        rows = p24.parse_sheet(raw)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not rows:
        raise HTTPException(400, "The spreadsheet has a header row but no organizations under it.")
    data = p24.load(db)
    group = p24.sheet_group(rows)
    summary = p24.merge_rows(data, rows, group)
    if group == "core":
        data["origin"] = f"Imported {body.filename}"
    p24.save(db, data)
    return {**summary, "rows": len(rows), "group": group}


@router.post("/potomac24/reset", status_code=204)
def reset_potomac24(db: Session = Depends(get_db)):
    """Drop in-app edits and imports and go back to the list that ships with NewsAI."""
    p24.reset(db)


def _find_org(data: dict, org_id: str) -> dict:
    org = next((o for o in data["organizations"] if o["id"] == org_id), None)
    if org is None:
        raise HTTPException(404, "That organization isn't on the list (it may have been removed).")
    return org


@router.post("/scan", response_model=ScanOut)
def scan_sources(body: SourceScanIn, db: Session = Depends(get_db)):
    """Latest items from your active sources, or from the free public starter feeds. Saves nothing."""
    if body.scope == "saved":
        rows = db.scalars(select(Source).where(Source.type != "manual", Source.active.is_(True)).order_by(Source.name)).all()
        feeds = [
            {"id": f"src-{s.id}", "name": s.name, "type": s.type, "url": s.url, "category": s.category,
             "selectors": s.selectors, "added": True}
            for s in rows
        ]
    else:
        added = {u.rstrip("/") for row in db.execute(select(Source.url, Source.feed_url)) for u in row if u}
        feeds = [
            {"id": f"sug-{n}", **s, "added": s["url"].rstrip("/") in added}
            for n, s in enumerate(suggested_sources())
        ]
    orgs = [
        {"id": f["id"], "name": f["name"], "feeds": [{
            "id": f["id"], "label": f["category"], "channel": "news", "type": f["type"], "url": f["url"],
            "category": f["category"], "selectors": f.get("selectors"), "added": f["added"],
        }]}
        for f in feeds
    ]
    return _keep(db, f"sources:{body.scope}", potomac24_scan.scan(orgs))


@router.get("/scan", response_model=ScanOut | None)
def saved_source_scan(scope: Literal["saved", "suggested"] = "saved", db: Session = Depends(get_db)):
    """The last scan of your sources or of the free public feeds, as saved (null if never scanned)."""
    return _saved(db, f"sources:{scope}")


@router.post("/read", response_model=ReadOut)
def read_article(body: ReadIn):
    """Pull the full text of one article page (for reading a scan result in place). Saves nothing."""
    url = str(body.url)
    try:
        with client() as http:
            doc = fetch_and_extract(url, http, apify=True)  # a site that refuses the app: through Apify
    except Exception as e:  # noqa: BLE001
        return ReadOut(ok=False, url=url, error=f"Couldn't open the page: {type(e).__name__}: {e}"[:400])
    if doc is None:
        return ReadOut(
            ok=False,
            url=url,
            error="The page has no readable article text (it may be a paywall, video, event page or a list of links).",
        )
    return ReadOut(
        ok=True, url=url, title=doc.title, author=doc.author, published_at=doc.published_at,
        image_url=doc.image_url, text=doc.text[:30000],
    )


# The same answer for every organization, so it lives here rather than 16 times in the JSON.
_SOCIAL_VERDICT = {
    "linkedin": {"level": "no", "note": "LinkedIn requires a login and its terms forbid scraping. Needs LinkedIn's partner API, or follow by hand."},
    "facebook": {"level": "no", "note": "Facebook requires a login and its terms forbid scraping. Needs the Meta Graph API with page access."},
    "youtube": {
        "level": "no",
        "note": "YouTube's robots.txt blocks feed readers. Possible with a YouTube Data API key (free quota); not set up yet.",
    },
}


def _404():
    raise HTTPException(404, "Source not found")
