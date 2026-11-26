from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import Source
from app.schemas import PreviewItem, SourceIn, SourceOut, SourcePatch, SourceTestIn, SourceTestOut
from app.services.sources import fetch_source

router = APIRouter(prefix="/api/sources", tags=["sources"], dependencies=[Depends(require_admin)])


@router.get("", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return db.scalars(select(Source).order_by(Source.name)).all()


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
    src = db.get(Source, source_id) or _404()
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
    src = db.get(Source, source_id) or _404()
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
        {"name": "NASA News Releases", "type": "rss", "url": "https://www.nasa.gov/news-release/feed/", "category": "Science"},
        {"name": "NOAA News", "type": "website", "url": "https://www.noaa.gov/news", "category": "Climate"},
        {"name": "SEC Press Releases", "type": "rss", "url": "https://www.sec.gov/news/pressreleases.rss", "category": "Business"},
        {"name": "The White House", "type": "website", "url": "https://www.whitehouse.gov/news/", "category": "Politics"},
        {"name": "NYT Technology", "type": "rss", "url": "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml", "category": "Technology"},
    ]


def _404():
    raise HTTPException(404, "Source not found")
