"""Fill in missing source publish times for sources of existing drafts.

New articles get this automatically (page text while extracting, then the AI fact sheet). This
script catches up the ones fetched before that existed.

    python scripts/backfill_pubdates.py          # read the date printed in each article's text (free)
    python scripts/backfill_pubdates.py --ai     # then ask the AI for the ones still missing
    python scripts/backfill_pubdates.py --dry    # show what would change, save nothing
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import GeneratedArticleSource, RawArticle  # noqa: E402
from app.services import pubdate  # noqa: E402
from app.services.llm.router import LLMError, get_router  # noqa: E402
from app.services.writer import MAX_SOURCE_CHARS, PUBLISHED_AT_ASK  # noqa: E402

SYSTEM = "You read ONE news article and report only when it was published. Return JSON: {\"published_at\": str|null}"

use_ai, dry = "--ai" in sys.argv, "--dry" in sys.argv

with SessionLocal() as db:
    rows = db.scalars(
        select(RawArticle)
        .where(RawArticle.id.in_(select(GeneratedArticleSource.raw_article_id)), RawArticle.text.is_not(None))
        .order_by(RawArticle.id.desc())
    ).all()
    todo = [a for a in rows if not pubdate.has_time(a.published_at)]
    print(f"{len(todo)} of {len(rows)} draft sources have no publish time")
    filled = 0
    for a in todo:
        found = pubdate.from_text(a.text)
        how = "text"
        if not pubdate.has_time(found) and use_ai:
            user = (f"OUTLET: {a.source.name}\nTITLE: {a.title}\n\nARTICLE TEXT:\n{a.text[:MAX_SOURCE_CHARS]}"
                    + PUBLISHED_AT_ASK)
            try:
                data, _ = get_router().complete_json("facts", SYSTEM, user)
                found, how = pubdate.better(found, pubdate.parse_ai(data.get("published_at"))), "ai"
            except LLMError as e:
                print(f"  #{a.id} AI failed: {e}")
        new = pubdate.better(a.published_at, found)
        if new != a.published_at:
            filled += 1
            print(f"  #{a.id} {a.source.name}: {a.published_at} -> {new} ({how})")
            a.published_at = new
    if dry:
        db.rollback()
        print(f"dry run: {filled} would change")
    else:
        db.commit()
        print(f"updated {filled}")
