import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import Source
from app.schemas import (
    PreviewItem,
    ReadIn,
    ReadOut,
    ScanIn,
    ScanOut,
    SourceScanIn,
    SourceIn,
    SourceOut,
    SourcePatch,
    SourceTestIn,
    SourceTestOut,
)
from app.services import potomac24_scan
from app.services.extract import fetch_and_extract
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


_POTOMAC24_LIST = Path(__file__).resolve().parent.parent / "data" / "potomac24_sources.json"


def _load_potomac24(db: Session) -> dict:
    data = json.loads(_POTOMAC24_LIST.read_text(encoding="utf-8"))
    added = {u.rstrip("/") for row in db.execute(select(Source.url, Source.feed_url)) for u in row if u}
    for org in data["organizations"]:
        caps = org.setdefault("capabilities", {})
        for channel, verdict in _SOCIAL_VERDICT.items():
            caps.setdefault(channel, verdict if org["links"].get(channel) else {"level": "none", "note": "No link in the sheet."})
        for feed in org["feeds"]:
            feed["added"] = feed["url"].rstrip("/") in added
    return data


@router.get("/potomac24")
def potomac24_sources(db: Session = Depends(get_db)):
    """The Potomac24 organization list (from Assets/Source/*.xlsx), each feed marked if it is already a source.

    Kept as a JSON file for now; it moves to the database once the list settles.
    """
    return _load_potomac24(db)


@router.post("/potomac24/scan", response_model=ScanOut)
def scan_potomac24(body: ScanIn | None = None, db: Session = Depends(get_db)):
    """Fetch the latest items from every feed in the list (or the given organizations). Saves nothing."""
    orgs = _load_potomac24(db)["organizations"]
    ids = set(body.org_ids) if body and body.org_ids else None
    return potomac24_scan.scan(orgs, ids)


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
    return potomac24_scan.scan(orgs)


@router.post("/read", response_model=ReadOut)
def read_article(body: ReadIn):
    """Pull the full text of one article page (for reading a scan result in place). Saves nothing."""
    url = str(body.url)
    try:
        with client() as http:
            doc = fetch_and_extract(url, http)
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
