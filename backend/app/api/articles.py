from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, current_user, require_user
from app.db import get_db
from app.api.transcripts import _public_base
from app.models import DeskItem, GeneratedArticle, GeneratedArticleSource, RawArticle, Source, StoryCluster, Upload
from app.schemas import (
    ArticleCard,
    ArticleDetail,
    ArticlePatch,
    HeadlineIdeasOut,
    ImageGenerateIn,
    ImageRemakeIn,
    ImageUploadIn,
    ImageSearchIn,
    ImageTextIn,
    PolishIn,
    PolishOut,
    RegenerateIn,
    ReviewIn,
)
from app.services.categories import CATEGORIES
from app.services.llm.router import LLMError
from app.services import claude, daily_desk, draft_info, news_card, editorial, image_edit, images, p24_categories, pdf_export, photo_text, radar, review_state, social, social_posts
from app.services import article_views, body_images, opportunity_story, source_photos, web_check, wordpress_send
from app.services import links as link_tools
from app.services.opportunity_story import is_card_source, regenerate_note, regenerate_prompt
from app.services.writer import (
    fact_check,
    generate_for_cluster,
    generate_from_sources,
    headline_options,
    polish_body,
    slugify,
    style_note_for,
    word_range_note,
)

router = APIRouter(prefix="/api/articles", tags=["articles"], dependencies=[Depends(require_user)])

def _card(a: GeneratedArticle, dates: list[dict] | None = None) -> ArticleCard:
    card = ArticleCard.model_validate(a)
    card.apply_links = draft_info.action_links(a)
    card.link_count = draft_info.link_count(a)
    card.key_dates = dates or []
    names = sorted({s.source.name for s in a.sources})
    card.source_names, card.source_count = names, len(a.sources)
    card.source_headlines = _source_headlines(a)
    card.social_posts = social_posts.post_links(s.url for s in a.sources)
    card.website_url = next((s.url for s in a.sources if s.url and not social_posts.platform_of(s.url)), None)
    card.fact_verdict = (a.fact_check or {}).get("verdict")
    card.needs = review_state.state_of(a)
    published = [s.published_at for s in a.sources if s.published_at]
    card.source_published_at = max(published) if published else None
    return card


def _source_headlines(a: GeneratedArticle) -> list[dict]:
    """The real headlines of the source pages (newest first, one per wording), for "Original headline" on the card.
    Funding / Pitch / Events cards are left out: they're our own records, not a published headline."""
    seen, out = set(), []
    srcs = sorted(a.sources, key=lambda s: s.published_at.timestamp() if s.published_at else 0.0, reverse=True)
    for s in srcs:
        title = " ".join((s.title or "").split())
        if not title or (s.url or "").startswith(opportunity_story.INTERNAL_SOURCE_URL):
            continue
        key = title.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append({"source": s.source.name if s.source else "", "title": title, "url": s.url})
    return out


def _from_source(word: str):
    """Drafts with a source from this outlet: its name or a page URL contains the word (case ignored). Drafts written
    from Funding / Pitch / Events cards count too when the card's text names it (an Eventbrite event card says
    "Apply at: https://www.eventbrite.com/...")."""
    like = f"%{word.lower()}%"
    return exists().where(
        GeneratedArticleSource.generated_article_id == GeneratedArticle.id,
        RawArticle.id == GeneratedArticleSource.raw_article_id,
        Source.id == RawArticle.source_id,
        or_(
            func.lower(Source.name).like(like),
            func.lower(RawArticle.url).like(like),
            and_(RawArticle.url.like(f"{opportunity_story.INTERNAL_SOURCE_URL}%"), func.lower(RawArticle.text).like(like)),
        ),
    )


def _from_orgs(org_ids: list[str]):
    """Drafts written from a Daily Desk item of one of these organizations (its website, web news or a post)."""
    return exists().where(DeskItem.article_id == GeneratedArticle.id, DeskItem.org_id.in_(org_ids))


@router.get("", response_model=dict)
def list_articles(
    status: str | None = None,
    checked: Literal["yes", "no"] | None = Query(None, description="drafts somebody opened (Checked) | nobody opened (In review)"),
    q: str | None = None,
    category: str | None = None,
    story_type: str | None = Query(None, description="news | event | funding | pitch"),
    date_from: date | None = Query(None, description="First day (Eastern time) the draft was written"),
    date_to: date | None = Query(None, description="Last day (Eastern time), inclusive"),
    hide: list[str] = Query([], description="Hide drafts from these outlets (e.g. eventbrite): a word in the source name or URL"),
    stream: str | None = Query(None, description="p24 (Potomac24 News Review) | general (General News Review); none = all"),
    region: str | None = Query(None, description="General news: DC | MD | VA | PA"),
    org: list[str] = Query([], description="Only drafts from these organizations (ids from GET /api/desk/orgs, the News from picker)"),
    needs: str | None = Query(None, description="ready | photo | text: only drafts in review with this still open"),
    sort: str = Query("source", description="source: newest source article first | written: newest draft first"),
    page: int = Query(1, ge=1),
    size: int = Query(24, ge=1, le=100),
    db: Session = Depends(get_db),
    me: CurrentUser = Depends(current_user),
):
    stmt = select(GeneratedArticle).options(
        selectinload(GeneratedArticle.sources).selectinload(RawArticle.source)
    )
    count_stmt = select(func.count(GeneratedArticle.id))
    filters = []
    # The day filter applies to everything on the page (tab counts too); the status tab does not limit them.
    day_filters = []
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    if date_from:
        day_filters.append(GeneratedArticle.created_at >= daily_desk.day_bounds(date_from)[0])
    if date_to:
        day_filters.append(GeneratedArticle.created_at < daily_desk.day_bounds(date_to)[1])
    if stream:  # the two review pages never mix: drafts made before streams existed are Potomac24 ("p24")
        day_filters.append(GeneratedArticle.stream == stream)
    orgs = list(dict.fromkeys(o.strip() for o in org if o and o.strip()))[:200]
    if orgs:  # "News from": drafts written from a Daily Desk item (website, web news or post) of these organizations
        day_filters.append(_from_orgs(orgs))
    # How many drafts each hidden outlet keeps out of these days (before hiding), and the outlets in these days,
    # for the "hide another outlet" menu.
    words = list(dict.fromkeys(w.strip() for w in hide if w and w.strip()))[:20]
    hidden_counts = {}
    for w in words:
        c = select(func.count(GeneratedArticle.id)).where(_from_source(w))
        for f in day_filters:
            c = c.where(f)
        hidden_counts[w] = db.scalar(c) or 0
    outlets = (
        select(Source.name, func.count(func.distinct(GeneratedArticle.id)))
        .join(RawArticle, RawArticle.source_id == Source.id)
        .join(GeneratedArticleSource, GeneratedArticleSource.raw_article_id == RawArticle.id)
        .join(GeneratedArticle, GeneratedArticle.id == GeneratedArticleSource.generated_article_id)
        .group_by(Source.name)
    )
    for f in day_filters:
        outlets = outlets.where(f)
    day_filters += [~_from_source(w) for w in words]
    filters.extend(day_filters)
    if status:
        filters.append(GeneratedArticle.status == status)
    seen = article_views.is_checked(me)
    if checked:
        filters.append(seen if checked == "yes" else ~seen)
    if q:
        like = f"%{q}%"
        filters.append(or_(GeneratedArticle.headline.ilike(like), GeneratedArticle.summary.ilike(like)))
    # Topic counts respect the other filters but not the topic filter itself; type counts (the badges' filter)
    # likewise ignore the type filter.
    # Each pill row's counts respect the other filters but not its own (state pills likewise).
    by_topic = GeneratedArticle.category == category if category else None
    by_type = GeneratedArticle.story_type == story_type if story_type else None
    by_region = GeneratedArticle.region == region.upper() if region else None
    cat_stmt = select(GeneratedArticle.category, func.count()).group_by(GeneratedArticle.category)
    type_stmt = select(GeneratedArticle.story_type, func.count()).group_by(GeneratedArticle.story_type)
    region_stmt = select(GeneratedArticle.region, func.count()).where(GeneratedArticle.region.is_not(None)).group_by(GeneratedArticle.region)
    for f in filters + [x for x in (by_type, by_region) if x is not None]:
        cat_stmt = cat_stmt.where(f)
    for f in filters + [x for x in (by_topic, by_region) if x is not None]:
        type_stmt = type_stmt.where(f)
    for f in filters + [x for x in (by_topic, by_type) if x is not None]:
        region_stmt = region_stmt.where(f)
    filters += [f for f in (by_topic, by_type, by_region) if f is not None]
    # "Needs" pills (drafts in review only): each pill's count respects every other filter.
    needs_counts = {}
    if status == "draft":
        states = review_state.draft_states(db, stream)
        ids = select(GeneratedArticle.id)
        for f in filters:
            ids = ids.where(f)
        found = [states.get(i) for i in db.scalars(ids)]
        needs_counts = {s: found.count(s) for s in review_state.STATES}
        if needs in review_state.STATES:
            filters.append(GeneratedArticle.id.in_([i for i, s in states.items() if s == needs]))
    for f in filters:
        stmt, count_stmt = stmt.where(f), count_stmt.where(f)
    total = db.scalar(count_stmt) or 0
    if sort == "written":
        order = [GeneratedArticle.created_at.desc()]
    else:
        # Newest source first: when the outlet published the newest article behind the draft (the draft's own
        # date when no source has a date, e.g. a transcript).
        newest_source = (
            select(func.max(RawArticle.published_at))
            .join(GeneratedArticleSource, GeneratedArticleSource.raw_article_id == RawArticle.id)
            .where(GeneratedArticleSource.generated_article_id == GeneratedArticle.id)
            .correlate(GeneratedArticle)
            .scalar_subquery()
        )
        order = [func.coalesce(newest_source, GeneratedArticle.created_at).desc(), GeneratedArticle.id.desc()]
    rows = db.scalars(stmt.order_by(*order).offset((page - 1) * size).limit(size)).all()
    count_by_status = select(GeneratedArticle.status, func.count()).group_by(GeneratedArticle.status)
    for f in day_filters:
        count_by_status = count_by_status.where(f)
    counts = dict(db.execute(count_by_status).all())  # "draft" counts the checked ones too
    count_checked = select(func.count(GeneratedArticle.id)).where(GeneratedArticle.status == "draft", seen)
    for f in day_filters:
        count_checked = count_checked.where(f)
    dates = draft_info.key_dates(db, list(rows))
    opened = article_views.openers(db, [a.id for a in rows], me)
    items = [_card(a, dates.get(a.id)) for a in rows]
    for card in items:
        card.opened_by = opened.get(card.id, [])
        card.checked = card.status == "draft" and any(o["checked"] for o in card.opened_by)
    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "counts": counts,
        "checked_count": db.scalar(count_checked) or 0,
        "category_counts": dict(db.execute(cat_stmt).all()),
        "type_counts": dict(db.execute(type_stmt).all()),
        "region_counts": dict(db.execute(region_stmt).all()),
        "needs_counts": needs_counts,
        "hidden_counts": hidden_counts,
        "source_counts": dict(db.execute(outlets).all()),
    }


@router.get("/categories", response_model=list[str])
def list_categories():
    return CATEGORIES


def _get(db: Session, article_id: int) -> GeneratedArticle:
    """As saved now: another request may have changed it (a picture moved) while this one was at slow work."""
    db.flush()
    a = db.scalar(
        select(GeneratedArticle)
        .where(GeneratedArticle.id == article_id)
        .options(selectinload(GeneratedArticle.sources).selectinload(RawArticle.source))
        .execution_options(populate_existing=True)
    )
    if not a:
        raise HTTPException(404, "Article not found")
    a.key_dates = draft_info.key_dates(db, [a])[a.id]  # not a column: read by ArticleDetail
    return a


def _latest_pictures(db: Session, a: GeneratedArticle) -> None:
    """After slow work (a search, an AI picture), before adding to the picture list: what was added meanwhile stays."""
    db.refresh(a, ["image_candidates", "image_url", "image_credit"])


@router.get("/{article_id}", response_model=ArticleDetail)
def get_article(article_id: int, db: Session = Depends(get_db)):
    return _get(db, article_id)


@router.get("/{article_id}/views")
def get_views(article_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(current_user)):
    """Who opened this story (and, for admins, who has not)."""
    return article_views.report(db, article_id, me)


@router.post("/{article_id}/views")
def opened_story(article_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(current_user)):
    """The story was opened on its review page. A draft moves to Checked."""
    if db.scalar(select(GeneratedArticle.id).where(GeneratedArticle.id == article_id)) is None:
        raise HTTPException(404, "Article not found")
    article_views.record(db, article_id, me)
    return article_views.report(db, article_id, me)


@router.post("/{article_id}/uncheck")
def uncheck(article_id: int, db: Session = Depends(get_db), me: CurrentUser = Depends(current_user)):
    """Move a checked draft back to In review, until somebody opens it again."""
    article_views.uncheck(db, article_id)
    db.commit()
    return article_views.report(db, article_id, me)


@router.post("/{article_id}/links", response_model=ArticleDetail)
def find_links(article_id: int, db: Session = Depends(get_db)):
    """Read the draft's source pages again for their links (apply / register and the links in the article).
    For drafts written before links were kept; newer drafts have them already."""
    a = _get(db, article_id)
    if not any(draft_info.readable(s) for s in a.sources):
        raise HTTPException(409, "This draft has no website source to read links from (it was written from a card, a transcript or a social post).")
    stats = draft_info.read_links(db, a)
    if stats["read"] == 0:
        raise HTTPException(502, "The source pages couldn't be opened just now (the site may be down or blocking us). Try again later.")
    return _get(db, article_id)


@router.post("/{article_id}/images/source", response_model=ArticleDetail)
def source_photos_under_main(article_id: int, db: Session = Depends(get_db)):
    """Read the draft's source pages again and show their other photos under the main picture (no AI). New drafts get
    them when written; this is for older ones, and to put back photos taken out."""
    a = _get(db, article_id)
    if a.status == "published":
        raise HTTPException(409, "This story is published. Move it back to review before changing its pictures.")
    pages = any(draft_info.readable(s) for s in a.sources)
    if not pages and not any(s.images for s in a.sources):
        raise HTTPException(409, "This draft has no website source to take photos from.")
    stats = source_photos.fetch(db, a)
    if pages and stats["read"] == 0 and not stats["placed"]:
        raise HTTPException(502, "The source pages couldn't be opened just now (the site may be down or blocking us). Try again later.")
    return _get(db, article_id)


@router.post("/{article_id}/action-box", response_model=ArticleDetail)
def put_action_box(article_id: int, db: Session = Depends(get_db)):
    """Add (or refresh) the "How to get involved" box at the end of the story: the apply / register / donate /
    volunteer / take-part links of its sources. Source pages whose links were never read are read first (no AI).
    New drafts get the box when written; this is for older ones and after Find links."""
    a = _get(db, article_id)
    if a.status == "published":
        raise HTTPException(409, "This story is published. Move it back to review before changing its text.")
    if draft_info.needs_links(a):
        draft_info.read_links(db, a)
    draft_info.post_links_from_text(a)
    found = link_tools.story_action_links(a.sources)
    if not found:
        raise HTTPException(
            409,
            "No apply, register, donate, volunteer or survey links were found in this story's sources. "
            "You can still add a link by editing the text.",
        )
    a.body_md = link_tools.with_action_box(a.body_md, found)
    db.commit()
    return _get(db, article_id)


@router.patch("/{article_id}", response_model=ArticleDetail)
def update_article(
    article_id: int, body: ArticlePatch, db: Session = Depends(get_db), editor: str = Depends(require_user)
):
    a = _get(db, article_id)
    data = body.model_dump(exclude_unset=True)
    rights_confirmed = data.pop("image_rights_confirmed", None)
    rights_url = data.pop("image_rights_url", None)
    rights_urls = data.pop("image_rights_urls", None)
    if "category" in data:
        if data["category"] not in CATEGORIES:
            raise HTTPException(422, f"Unknown topic. Use one of: {', '.join(CATEGORIES)}")
    if data.get("p24_categories") is not None:
        cats, _ = p24_categories.load(db)
        known = p24_categories.normalize(data["p24_categories"], cats)
        unknown = [c for c in data["p24_categories"] if p24_categories._key(c) not in {p24_categories._key(k) for k in known}]
        if unknown:
            raise HTTPException(422, f"Not a potomac24.com category: {', '.join(unknown)}. Pick one from the list.")
        data["p24_categories"] = known
    # Placing or moving a picture leaves the text, so its checks still hold.
    body_changed = "body_md" in data and not body_images.same_text(data["body_md"], a.body_md)
    for k, v in data.items():
        setattr(a, k, v)
    if "headline" in data:
        a.slug = slugify(a.headline)
    if body_changed:
        # The automatic checks described the old text: re-score wording now (no LLM), and mark the
        # fact check as stale until the editor re-runs it.
        editorial.recheck_originality(a)
        editorial.mark_fact_check_stale(a)
    if rights_confirmed:
        for url in rights_urls or [rights_url]:
            editorial.confirm_image_rights(a, editor, url)
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/review", response_model=ArticleDetail)
def review_article(
    article_id: int, body: ReviewIn, db: Session = Depends(get_db), editor: str = Depends(require_user)
):
    a = _get(db, article_id)
    if body.action == "publish" and a.status != "approved":
        raise HTTPException(409, "Approve this draft before marking it as published.")
    if body.action in ("approve", "publish"):
        risks = editorial.review_risks(a)
        if risks and not body.override:
            raise HTTPException(
                409, "This draft has unresolved check warnings (" + ", ".join(risks) + "). Confirm to override."
            )
        if risks:
            editorial.record_override(a, body.action, risks, editor)
    a.status = {"approve": "approved", "reject": "rejected", "publish": "published", "reopen": "draft"}[body.action]
    if body.action == "reopen":
        article_views.uncheck(db, a.id)  # really back to In review, not to Checked
    a.reviewed_at = None if body.action == "reopen" else datetime.now(timezone.utc)
    if body.notes is not None:
        a.reviewer_notes = body.notes
    db.commit()
    return _get(db, article_id)


# What a rewrite keeps from the old fact_check: what the sources' double checks and the web searches found.
KEPT_CHECKS = ("source_check", "web_check", "google", "claude_research", "picture_reading")


def _add_web_pages(db: Session, a: GeneratedArticle) -> dict:
    """Rewrite > Use web search: find the story on the web (services/web_check.for_rewrite), read the pages that
    tell the same story and add them to the draft's sources. Returns what happened, saved as fact_check.web_rewrite
    for the Review page: {"searched_at", "query", "providers", "errors", "added": [...], "not_added": [...],
    "same", "opened", "google_reused"}."""
    res = web_check.for_rewrite(db, a)
    added = []
    got, not_added = web_check.read_pages(db, res.pop("to_add"))
    for raw in got:
        if raw not in a.sources:
            social_posts.add_to_draft(db, a.id, raw, "web")
            added.append({"url": raw.url, "title": raw.title, "outlet": web_check._host(raw.url)})
    res["photos_added"] = daily_desk.add_photos(a, web_check.coverage_photos(res, {s.image_url for s in a.sources if s.image_url}))
    summary = {"searched_at": res["checked_at"], "query": res["query"], "providers": res["providers"],
               "errors": res["errors"], "added": added, "not_added": not_added, "same": res["same"],
               "opened": len(res["pages"]), "google_reused": res["google_reused"]}
    a.fact_check = {**(a.fact_check or {}), "web_check": res, "web_rewrite": summary}
    db.commit()
    db.refresh(a)
    return summary


@router.post("/{article_id}/regenerate", response_model=ArticleDetail)
def regenerate_article(article_id: int, body: RegenerateIn, request: Request, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before rewriting it.")
    web = None
    if body.use_web:
        from app.services import websearch

        if not any(websearch.configured(p) for p in websearch.PROVIDERS):
            raise HTTPException(409, "No web search is switched on, so the web can't be read. Switch one on in "
                                     "Settings > Web search, or rewrite without Use web search.")
        if not a.sources and not a.headline:
            raise HTTPException(409, "This draft has no headline or sources to search the web for.")
        web = _add_web_pages(db, a)
        a = _get(db, article_id)
    if a.cluster_id is None and social_posts.read_links_for_draft(db, a):
        a = _get(db, article_id)  # a report or program page the post or article links to joined the sources
    kept = {k: v for k, v in (a.fact_check or {}).items() if k in KEPT_CHECKS and v}
    cluster = db.get(StoryCluster, a.cluster_id) if a.cluster_id else None
    tone = body.tone if not (body.min_words or body.max_words) or body.tone not in ("brief", "detailed") else "neutral"
    note = style_note_for(tone, body.note)
    length = word_range_note(body.min_words, body.max_words)
    try:
        if cluster is not None:
            # The story's own articles, plus any page the editor (or Use web search) added to the draft.
            from app.services.writer import MAX_COMPOSE_SOURCES, _pick_sources

            note = " ".join(n for n in (note, length) if n) or None
            own = _pick_sources(cluster)
            added = [s for s in a.sources if s not in own and s.text]
            if added:
                generate_from_sources(db, (own + added)[:MAX_COMPOSE_SOURCES], cluster=cluster, style_note=note, existing=a)
            else:
                generate_for_cluster(db, cluster, style_note=note, existing=a)
        else:
            # Built from hand-picked articles (or its story was deleted): rewrite from the same sources.
            sources = list(a.sources)
            if not sources:
                raise HTTPException(409, "The source articles for this draft no longer exist, so it can't be rewritten.")
            extra = {}
            desk = None
            own = [s for s in sources if not claude.is_note(s.url)] or sources  # Claude's notes don't pick the writer
            if all(is_card_source(s.url) for s in own):
                # Written from Funding / Pitch competition / Event cards: same writer, and the card pictures again.
                photos = [c for c in a.image_candidates or [] if c.get("provider") in ("upload", "listing")]
                extra = {"writer_prompt": regenerate_prompt(db, sources), "provided_images": photos}
                note = regenerate_note(db, sources, note)
            elif all(s.url.startswith(radar.INTERNAL_SOURCE_URL + "/") for s in own):
                # Written from Scoop Radar records (SEC filings, federal awards): the scoop writer's rules again.
                extra = {"writer_prompt": "scoop_writer"}
                note = radar.roundup_note(len(sources), note)
            elif all(s.status == "manual" for s in own):
                # Written from a submitted transcript: keep its writer prompt and the editor's own photos.
                photos = [c for c in a.image_candidates or [] if c.get("provider") == "upload"]
                extra = {"writer_prompt": "transcript_writer", "provided_images": photos}
            else:
                # A Potomac24 Daily Desk draft: combine a post with its pages again, and never name LinkedIn,
                # websites or outlets in the story (the sources are for the editors).
                desk = db.scalar(select(DeskItem).where(DeskItem.article_id == a.id).limit(1))
                background = ((a.fact_check or {}).get("source_check") or {}).get("background")
                desk_note = social_posts.style_note(sources, p24=desk.stream != "general", background=background) if desk else None
                note = " ".join(n for n in (desk_note, note) if n) or None
            note = " ".join(n for n in (note, length) if n) or None  # the editor's length is said last: it wins
            generate_from_sources(db, sources, style_note=note, existing=a, **extra)
            if desk is not None:  # the news card again, with the organization's logo
                daily_desk.story_pictures(db, a, desk, _public_base(request))
    except LLMError as e:
        if web is not None and web["added"]:
            raise HTTPException(503, f"{len(web['added'])} web page(s) were added to the sources, but the AI couldn't "
                                     f"rewrite just now: {e} Try Rewrite again (without Use web search).") from e
        raise HTTPException(503, str(e)) from e
    a = _get(db, article_id)
    # The new checks are on the new text; what the source checks and web searches found stays known.
    fc = dict(a.fact_check or {})
    for k, v in kept.items():
        fc.setdefault(k, v)
    if web is not None:  # what this rewrite read on the web (the Review page reports it)
        fc["web_rewrite"] = web
    a.fact_check = fc
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/recheck", response_model=ArticleDetail)
def recheck_article(article_id: int, db: Session = Depends(get_db)):
    """Re-run the wording check and the AI fact check on the current text (e.g. after manual edits)."""
    a = _get(db, article_id)
    editorial.recheck_originality(a)
    old = a.fact_check or {}
    # The general background the writer added is still background (the ones the editor kept in the text).
    a.fact_check = {**fact_check(db, a.body_md, list(a.sources), background=old.get("background")),
                    "overrides": old.get("overrides") or []}
    for keep in KEPT_CHECKS:  # what the sources' double checks, the web searches and Claude found stays known
        if old.get(keep):
            a.fact_check[keep] = old[keep]
    db.commit()
    return _get(db, article_id)


class WebCheckIn(BaseModel):
    query: str | None = Field(None, max_length=300)
    providers: list[str] | None = None


@router.post("/{article_id}/web-check", response_model=ArticleDetail)
def web_check_article(article_id: int, body: WebCheckIn | None = None, db: Session = Depends(get_db)):
    """Find this story on the web without AI: search its source's headline, or the editor's own words (DuckDuckGo,
    Bing News, Google through Apify and any other search switched on in .env, or only the ones chosen), open the
    top pages, say which tell the same story, and look for the draft's numbers and names in its sources and in
    those pages. Saved as fact_check.web_check."""
    from app.services import websearch

    a = _get(db, article_id)
    if not a.sources and not a.headline:
        raise HTTPException(409, "This draft has no headline or sources to search for.")
    body = body or WebCheckIn()
    providers = [p for p in dict.fromkeys(body.providers or []) if p]
    unknown = [p for p in providers if p not in websearch.PROVIDERS]
    if unknown:
        raise HTTPException(422, f"Unknown search: {', '.join(unknown)}.")
    off = [websearch.LABEL[p] for p in providers if not websearch.configured(p)]
    if off:
        raise HTTPException(409, f"{', '.join(off)} {'is' if len(off) == 1 else 'are'} not switched on in .env.")
    res = web_check.check_article(db, a, query=(body.query or "").strip() or None, providers=providers or None)
    if not res["providers"]:
        raise HTTPException(409, "No web search is switched on. Set DUCKDUCKGO_ENABLED or BING_NEWS_ENABLED (or a search key) in .env.")
    if not res["pages"] and res["errors"] and len(res["errors"]) == len(res["providers"]):
        raise HTTPException(502, "Every web search failed just now: " + " ".join(res["errors"].values()))
    _latest_pictures(db, a)
    # The same story's photos on other outlets' pages are offered in the picture list (not chosen).
    res["photos_added"] = daily_desk.add_photos(a, web_check.coverage_photos(res, {s.image_url for s in a.sources if s.image_url}))
    a.fact_check = {**(a.fact_check or {}), "web_check": res}
    db.commit()
    return _get(db, article_id)


class GoogleIn(BaseModel):
    query: str | None = Field(None, max_length=300)


GOOGLE_TOP = 10  # kept; the side panel shows the top 5 and can show the rest


def google_query(db: Session, a: GeneratedArticle) -> str:
    """What the Google panel searches by default: the editor's last Google search, else the words the draft was
    found with (its post's search), else its source's headline as a news search, else our headline."""
    fc = a.fact_check or {}
    last = (fc.get("google") or {}).get("query") or ((fc.get("source_check") or {}).get("search") or {}).get("query")
    if last:
        return last
    real = [s for s in a.sources if s.url and s.url.startswith("http") and (s.title or "").strip()]
    org = db.scalar(select(DeskItem.org_name).where(DeskItem.article_id == a.id).limit(1))
    if real:
        q = social_posts.search_query(real[0].title, org)
        if len(q.split()) >= 3:
            return q
    return " ".join((a.headline or "").split())


@router.post("/{article_id}/google", response_model=ArticleDetail)
def google_search(article_id: int, body: GoogleIn | None = None, db: Session = Depends(get_db)):
    """Search Google (through Apify: about a minute and a little credit each time) for this story, or for the
    editor's own words, and keep the top results as fact_check.google for the Review page's Google panel. Nothing
    is opened or added: the editor adds the pages they want with Add to draft."""
    from urllib.parse import urlparse

    from app.services import websearch

    a = _get(db, article_id)
    if not websearch.configured("apify_google"):
        raise HTTPException(409, "Google search is switched off. Set APIFY_GOOGLE_ENABLED=true (and an APIFY_TOKEN) in .env.")
    query = " ".join(((body.query if body else None) or "").split()) or google_query(db, a)
    if len(query.split()) < 2:
        raise HTTPException(422, "Type at least two words to search for.")
    try:
        hits = websearch._apify_google(query, GOOGLE_TOP)
    except websearch.SearchError as e:
        raise HTTPException(502, f"Google search didn't work just now: {e}") from e
    a.fact_check = {**(a.fact_check or {}), "google": {
        "query": query, "searched_at": datetime.now(timezone.utc).isoformat(),
        "results": [{"url": h.url, "title": h.title, "snippet": h.snippet, "outlet": (h.source or urlparse(h.url).hostname or "").removeprefix("www."),
                     "published_at": h.published_at.isoformat() if h.published_at else None} for h in hits]}}
    db.commit()
    return _get(db, article_id)


class AddSourceIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=1500)
    title: str | None = Field(None, max_length=500)


@router.post("/{article_id}/sources", response_model=ArticleDetail)
def add_source(article_id: int, body: AddSourceIn, db: Session = Depends(get_db)):
    """Read a web page (one the web search found, or any news link) and add it to the draft's sources. The text
    isn't rewritten here: the Review page offers Rewrite draft to work it in."""
    from urllib.parse import urlparse

    from app.services.picked import Pick, store_picks

    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before adding sources.")
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(422, "That isn't a web address. Paste a link that starts with https://.")
    if any(s.url == url for s in a.sources):
        raise HTTPException(409, "That page is already one of this draft's sources.")
    host = (urlparse(url).hostname or "").removeprefix("www.")
    # A site that turns the app away is read through Apify (about a minute; fetch/apify_reader.py).
    found, skipped = store_picks(db, [Pick(url=url, title=(body.title or "").strip(), outlet=host or "Web page", category="Business")],
                                 via_apify=True)
    if not found:
        why = skipped[0].reason if skipped else "no article text on the page"
        db.rollback()
        raise HTTPException(422, f"Couldn't use that page: {why}. Open it and copy what you need instead.")
    if found[0] in a.sources:
        raise HTTPException(409, "That page is already one of this draft's sources.")
    social_posts.add_to_draft(db, a.id, found[0], "web")
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/headlines", response_model=HeadlineIdeasOut)
def suggest_headlines(article_id: int, db: Session = Depends(get_db)):
    """Five alternative headlines for the current text. Nothing is saved until the editor picks one."""
    a = _get(db, article_id)
    try:
        return {"options": headline_options(db, a)}
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.post("/{article_id}/polish", response_model=PolishOut)
def polish_article(article_id: int, body: PolishIn, db: Session = Depends(get_db)):
    """A suggested edit of the body (shorter, simpler, …). Returned for preview; saving is a normal PATCH."""
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before editing it.")
    try:
        return polish_body(db, body.body_md or a.body_md, body.action, body.note)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


@router.post("/{article_id}/images/search", response_model=ArticleDetail)
def search_images(article_id: int, body: ImageSearchIn, db: Session = Depends(get_db)):
    """Search the free image libraries with the editor's own words and add the results to the picker. A public
    figure's full name also finds their free portrait (official Congress photo; Wikidata with BOT_CONTACT)."""
    a = _get(db, article_id)
    # The words may be a public figure's name: their portrait (if any) comes first.
    found = images.find_candidates([body.query], [], [body.query])
    if not found:
        raise HTTPException(
            404,
            f'No free images found for "{body.query}". Try simpler words (a place, an object or a setting), or a '
            "public figure's full name.",
        )
    _latest_pictures(db, a)
    existing = a.image_candidates or []
    known = {c["url"] for c in existing}
    a.image_candidates = [c for c in found if c["url"] not in known] + existing
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/images/generate", response_model=ArticleDetail)
def generate_image(article_id: int, body: ImageGenerateIn, request: Request, db: Session = Depends(get_db)):
    """Make a new AI picture from the editor's description (free Cloudflare Workers AI; 5-30 seconds). It goes
    first in the image list and becomes the draft's image, credited as an AI-generated illustration."""
    a = _get(db, article_id)
    try:
        cand = daily_desk.ai_image(db, body.description.strip(), _public_base(request), body.image_text, body.design)
    except image_edit.ImageEditError as e:
        raise HTTPException(503 if not image_edit.available() else 502, str(e)) from e
    if body.check and claude.feature_reason(db, "picture_check") is None:
        cand = _claude_checked(db, a, cand, body, _public_base(request))
    _latest_pictures(db, a)
    daily_desk.add_candidate(a, cand, select=True)
    db.commit()
    return _get(db, article_id)


def _claude_checked(db: Session, a: GeneratedArticle, cand: dict, body: ImageGenerateIn, base_url: str | None) -> dict:
    """Claude looks at the new AI picture (likeness, logos, stray or misspelled words, broken hands or faces). With a
    problem, the picture is made once more from Claude's corrected description and checked again; the first one is
    dropped. A check that can't run leaves the picture as it is, noted as not checked."""
    def check(c: dict) -> dict:
        return claude.check_picture(db, daily_desk.photo_bytes(db, c["url"]), c["instruction"], body.image_text, a.id)

    try:
        first = check(cand)
    except (claude.ClaudeError, image_edit.ImageEditError) as e:
        return {**cand, "claude_check": {"ok": None, "error": str(e)[:300]}}
    if first["ok"] or not first["better_description"]:
        return {**cand, "claude_check": {"ok": first["ok"], "problems": first["problems"], "cost": first["cost"]}}
    try:
        again = daily_desk.ai_image(db, first["better_description"], base_url, body.image_text, body.design)
        second = check(again)
    except (claude.ClaudeError, image_edit.ImageEditError) as e:
        return {**cand, "claude_check": {"ok": False, "problems": first["problems"], "cost": first["cost"],
                                         "redraw_error": str(e)[:300]}}
    news_card.drop_uploads(db, [cand])  # the first picture is replaced, not kept
    return {**again, "claude_check": {"ok": second["ok"], "problems": second["problems"], "redrawn": True,
                                      "first_problems": first["problems"], "first_description": cand["instruction"],
                                      "cost": round(first["cost"] + second["cost"], 4)}}


def _claude_call(fn, *args):
    try:
        return fn(*args)
    except claude.ClaudeUnavailable as e:
        raise HTTPException(409, str(e)) from e
    except claude.ClaudeError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/{article_id}/claude/research", response_model=ArticleDetail)
def claude_research(article_id: int, db: Session = Depends(get_db)):
    """Claude searches the web for this story and reads what it finds (about 1-2 minutes). Its notes, each fact with
    its page, join the draft's sources; the text isn't changed until the editor rewrites."""
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before researching it.")
    _claude_call(claude.research, db, a)
    return _get(db, article_id)


@router.post("/{article_id}/claude/read-pictures", response_model=ArticleDetail)
def claude_read_pictures(article_id: int, db: Session = Depends(get_db)):
    """Claude reads the story's photos and flyers: their text and facts join the draft's sources, and what each
    shows becomes its alt text."""
    a = _get(db, article_id)
    if a.status in ("approved", "published"):
        raise HTTPException(409, f"This article is {a.status}. Move it back to review before reading its pictures.")
    _claude_call(claude.read_pictures, db, a)
    return _get(db, article_id)


@router.post("/{article_id}/claude/picture-prompt")
def claude_picture_prompt(article_id: int, db: Session = Depends(get_db)):
    """Claude writes the description for a new AI picture from the story and its real photos (nothing is made yet)."""
    return _claude_call(claude.picture_prompt, db, _get(db, article_id))


@router.post("/{article_id}/images/card", response_model=ArticleDetail)
def redraw_news_card(article_id: int, request: Request, db: Session = Depends(get_db)):
    """Draw the Potomac24 news card again from the current headline (no AI, instant): with the organization's logo
    for a Daily Desk draft. It replaces the old card and becomes the draft's image."""
    from app.services import news_card
    from app.services.writer import card_label

    a = _get(db, article_id)
    desk = db.scalar(select(DeskItem).where(DeskItem.article_id == a.id).limit(1))
    try:
        if desk is not None:
            daily_desk.story_pictures(db, a, desk, _public_base(request))
            card = next((c for c in a.image_candidates or [] if c.get("provider") == "card"), None)
        else:
            card = news_card.candidate(db, a.headline, card_label(a.p24_categories, a.category), base_url=_public_base(request))
            news_card.drop_uploads(db, [c for c in a.image_candidates or [] if c.get("provider") == "card"], a.body_md)
            a.image_candidates = [c for c in a.image_candidates or [] if c.get("provider") != "card"]
            daily_desk.add_candidate(a, card)
    except news_card.CardError as e:
        raise HTTPException(409, str(e)) from e
    if card is None:
        raise HTTPException(502, "The news card couldn't be drawn. Try again.")
    a.image_url, a.image_credit = card["url"], card["credit"]
    db.commit()
    return _get(db, article_id)


@router.get("/{article_id}/images/photo")
def card_photo(article_id: int, url: str = Query(..., min_length=8, max_length=2000), db: Session = Depends(get_db)):
    """One of this draft's own pictures (or its organization's logo), sent through the API so the news card
    studio in the browser may draw it into a card (other sites don't let a page copy their pictures). Only
    pictures already in the draft's list: not a way to fetch any address. Shrunk to at most 1600 px."""
    import io

    from PIL import Image, UnidentifiedImageError

    a = _get(db, article_id)
    allowed = set()
    for c in a.image_candidates or []:
        allowed.update(u for u in (c.get("url"), c.get("thumb"), (c.get("card") or {}).get("logo_url")) if u)
    if url not in allowed:
        raise HTTPException(404, "That picture isn't in this draft's image list. Pick one from the Images panel.")
    try:
        data = daily_desk.photo_bytes(db, url)
        img = Image.open(io.BytesIO(data))
        img.load()
    except image_edit.ImageEditError as e:
        raise HTTPException(502, str(e)) from e
    except (UnidentifiedImageError, OSError) as e:
        raise HTTPException(422, "That picture couldn't be read. Pick another one.") from e
    img.thumbnail((1600, 1600), Image.LANCZOS)
    buf = io.BytesIO()
    if img.mode in ("RGBA", "LA", "P") and (img.mode != "P" or "transparency" in img.info):
        img.convert("RGBA").save(buf, "PNG", optimize=True)  # a logo keeps its see-through background
        ctype = "image/png"
    else:
        img.convert("RGB").save(buf, "JPEG", quality=88)
        ctype = "image/jpeg"
    return Response(content=buf.getvalue(), media_type=ctype, headers={"Cache-Control": "private, max-age=3600"})


class DesignedCardIn(BaseModel):
    upload_id: str = Field(..., min_length=32, max_length=32)
    template: str = Field(..., min_length=1, max_length=40)
    photo_url: str | None = Field(None, max_length=2000)


@router.post("/{article_id}/images/design", response_model=ArticleDetail)
def use_designed_card(article_id: int, body: DesignedCardIn, request: Request, db: Session = Depends(get_db)):
    """Use a news card the editor designed in the card studio (made in the browser from a template, then uploaded).
    With a photo on it, the card keeps that photo's credit and rights status: another outlet's photo still needs
    the editor to confirm rights. It goes first in the image list and becomes the draft's image."""
    a = _get(db, article_id)
    up = db.get(Upload, body.upload_id)
    if up is None or not (up.content_type or "").startswith("image/"):
        raise HTTPException(404, "The card picture wasn't found. Make it again.")
    photo = None
    if body.photo_url:
        photo = next((c for c in a.image_candidates or [] if body.photo_url in (c.get("url"), c.get("thumb"))), None)
        if photo is None:
            raise HTTPException(404, "The photo on the card isn't in this draft's image list any more. Pick another.")
    url = daily_desk.upload_url(up.id, _public_base(request))
    cand = {
        "url": url,
        "thumb": url,
        "credit": "Potomac24",
        "provider": "design",
        "design_template": body.template.strip(),
        "license": "Potomac24 news card: free to use",
        "safe": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if photo is not None:
        cand.update(
            credit=photo.get("credit") or "Photo",
            license=f"Potomac24 news card with a photo: {photo.get('license') or photo.get('credit') or 'see credit'}",
            safe=bool(photo.get("safe")),
            based_on=photo.get("url"),
            **{k: photo[k] for k in ("outlet", "rights_confirmed", "rights_confirmed_by") if photo.get(k)},
        )
    daily_desk.add_candidate(a, cand, select=True)
    db.commit()
    return _get(db, article_id)


class ImageLinkIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=1500)
    credit: str | None = Field(None, max_length=300)


def _image_from_link(url: str) -> tuple[str, str | None]:
    """(picture address, page address) from a link to a picture, or to a page whose main photo (og:image) is
    taken. Raises HTTPException with a readable reason."""
    import io

    from PIL import Image, UnidentifiedImageError

    from app.services import org_images

    def picture(address: str) -> bool:
        data = image_edit.download(address)
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except (UnidentifiedImageError, OSError):
            return False
        if img.width < 300 or img.height < 200:
            raise HTTPException(422, f"That picture is only {img.width} x {img.height} pixels: too small for a story. Find a bigger one.")
        return True

    try:
        if picture(url):
            return url, None
        page = image_edit.download(url).decode("utf-8", "replace")
        photo = org_images.parse(page[:600_000], url).get("photo")
        if not photo:
            raise HTTPException(422, "That page has no main photo the app can find. Open it, right-click the picture and "
                                     "copy the image address, then paste that here.")
        if not picture(photo):
            raise HTTPException(422, "The page's main photo couldn't be read as a picture. Try the picture's own address.")
        return photo, url
    except image_edit.ImageEditError as e:
        raise HTTPException(422, str(e).replace("original photo", "picture")) from e


@router.post("/{article_id}/images/link", response_model=ArticleDetail)
def add_image_link(article_id: int, body: ImageLinkIn, db: Session = Depends(get_db)):
    """Add a picture the editor found: a link to the picture itself, or to a page (its main photo is taken). It is
    someone else's photo, so its rights must be confirmed before approving. It becomes the draft's image."""
    from urllib.parse import urlparse

    a = _get(db, article_id)
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(422, "That isn't a web address. Paste a link that starts with https://.")
    image_url, page = _image_from_link(url)
    owner = (urlparse(page or image_url).hostname or "the web").removeprefix("www.")
    cand = images.source_candidate(image_url, owner, page or image_url)
    cand.update(provider="link", added_at=datetime.now(timezone.utc).isoformat())
    if (body.credit or "").strip():
        cand["credit"] = body.credit.strip()[:300]
    _latest_pictures(db, a)
    daily_desk.add_candidate(a, cand, select=True)
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/images/upload", response_model=ArticleDetail)
def use_uploaded_image(article_id: int, body: ImageUploadIn, request: Request, db: Session = Depends(get_db)):
    """Use a photo the editor uploaded: added first to the image list and chosen as the draft's image
    (select=false: only added, to be placed inside the story)."""
    a = _get(db, article_id)
    up = db.get(Upload, body.upload_id)
    if up is None:
        raise HTTPException(404, "The uploaded photo wasn't found. Upload it again.")
    url = f"{_public_base(request)}/api/uploads/{up.id}"
    cand = {
        "url": url,
        "thumb": url,
        "credit": (body.credit or "").strip() or "Photo provided to Potomac24",
        "provider": "upload",
        "license": "Uploaded by the newsroom",
        "safe": True,
        "filename": up.filename,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    daily_desk.add_candidate(a, cand, select=body.select)
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/images/remake", response_model=ArticleDetail)
def remake_image(article_id: int, body: ImageRemakeIn, request: Request, db: Session = Depends(get_db)):
    """Remake one of the draft's photos with AI (slow: up to a minute or two). The new picture is stored with
    the uploads, added first to the image list and used as the draft's image. It keeps the original's credit
    and its rights status: a remake of an outlet's photo still needs the editor to confirm rights."""
    a = _get(db, article_id)
    orig = next((c for c in a.image_candidates or [] if c.get("url") == body.source_url), None)
    if orig is None:
        raise HTTPException(404, "That photo isn't in this draft's image list. Pick one from the Image panel.")
    if not image_edit.available():
        raise HTTPException(
            503,
            "AI image remake isn't set up. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, or several "
            "accounts in CLOUDFLARE_ACCOUNTS (free Cloudflare Workers AI), on the server.",
        )
    try:
        data = daily_desk.photo_bytes(db, body.source_url)
        out = image_edit.remake(data, body.instruction, body.image_text)
    except image_edit.ImageEditError as e:
        raise HTTPException(404 if "no longer exists" in str(e) else 502, str(e)) from e
    remade = daily_desk.remake_candidate(db, orig, out, body.instruction, _public_base(request))
    _latest_pictures(db, a)
    a.image_candidates = [remade, *(a.image_candidates or [])]
    a.image_url, a.image_credit = remade["url"], remade["credit"]
    db.commit()
    return _get(db, article_id)


@router.post("/{article_id}/images/text", response_model=ArticleDetail)
def add_text_to_image(article_id: int, body: ImageTextIn, request: Request, db: Session = Depends(get_db)):
    """Put the editor's exact words (and the photo's credit) on one of the draft's pictures. Instant, no AI. The
    result goes first in the image list and becomes the draft's image; the original stays in the list."""
    a = _get(db, article_id)
    orig = next((c for c in a.image_candidates or [] if c.get("url") == body.source_url), None)
    if orig is None:
        raise HTTPException(404, "That picture isn't in this draft's image list. Pick one from the Image panel.")
    try:
        photo_text.check_allowed(orig)
        data = daily_desk.photo_bytes(db, photo_text.base_picture(orig))
        credit = photo_text.credit_for(orig) if body.show_credit else None
        out = photo_text.render(data, body.text, body.position, credit)
    except photo_text.PhotoTextError as e:
        raise HTTPException(409, str(e)) from e
    except image_edit.ImageEditError as e:
        raise HTTPException(404 if "no longer exists" in str(e) else 502, str(e)) from e
    _latest_pictures(db, a)
    cand = photo_text.text_candidate(db, orig, out, body.text, _public_base(request))
    daily_desk.add_candidate(a, cand, select=True)
    db.commit()
    return _get(db, article_id)


# ---- One-click social pack ----------------------------------------------------------------------------------


class SocialIn(BaseModel):
    note: str | None = Field(None, max_length=500)


class SocialCard(BaseModel):
    kind: str = "fact"
    title: str = ""
    text: str = ""
    big: str = ""
    credit: str = ""


class SocialNewsletter(BaseModel):
    headline: str = ""
    blurb: str = ""


class SocialPatch(BaseModel):
    linkedin: str | None = Field(None, max_length=3000)
    x_thread: list[str] | None = Field(None, max_length=6)
    newsletter: SocialNewsletter | None = None
    instagram_caption: str | None = Field(None, max_length=2200)
    cards: list[SocialCard] | None = Field(None, max_length=6)


@router.get("/{article_id}/social")
def get_social(article_id: int, db: Session = Depends(get_db)):
    """The article's social pack, or null when none was made yet."""
    return _get(db, article_id).social_pack


@router.post("/{article_id}/social")
def make_social(article_id: int, body: SocialIn, db: Session = Depends(get_db)):
    """Write (or rewrite) the social pack from the article as it is now."""
    a = _get(db, article_id)
    if not (a.body_md or "").strip():
        raise HTTPException(409, "The article has no text yet, so there's nothing to post about.")
    try:
        return social.build(db, a, body.note)
    except LLMError as e:
        raise HTTPException(503, str(e)) from e


class SocialImageIn(BaseModel):
    kind: str = Field(pattern="^(original|ai)$")


@router.post("/{article_id}/social/image")
def social_image(article_id: int, body: SocialImageIn, request: Request, db: Session = Depends(get_db)):
    """Use the draft's original photo or a new AI-made picture on the social pack (AI: up to a minute)."""
    a = _get(db, article_id)
    try:
        return social.set_picture(db, a, body.kind, _public_base(request))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    except image_edit.ImageEditError as e:
        raise HTTPException(503 if not image_edit.available() else 502, str(e)) from e


@router.get("/{article_id}/social/photo")
def social_photo(article_id: int, url: str = Query(..., max_length=2000), db: Session = Depends(get_db)):
    """The bytes of one of the draft's pictures, so the browser can draw it on slides and download the result
    (a photo loaded straight from another website can't be saved from a canvas)."""
    a = _get(db, article_id)
    if not social.photo_allowed(a, url):
        raise HTTPException(404, "That picture isn't part of this draft.")
    try:
        data = daily_desk.photo_bytes(db, url)
    except image_edit.ImageEditError as e:
        raise HTTPException(502, str(e)) from e
    ctype = "image/png" if data[1:4] == b"PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "private, max-age=3600"})


@router.patch("/{article_id}/social")
def edit_social(article_id: int, body: SocialPatch, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    try:
        return social.save_edits(db, a, body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.delete("/{article_id}", status_code=204)
def delete_article(article_id: int, db: Session = Depends(get_db)):
    a = _get(db, article_id)
    db.delete(a)
    db.commit()


def _stored_picture(db: Session, url: str) -> bytes | None:
    """An uploaded picture straight from the database (its address may have no host)."""
    m = daily_desk._UPLOAD_URL.search(url)
    up = db.get(Upload, m.group(1)) if m else None
    return up.data if up else None


class WordPressIn(BaseModel):
    override: bool = False  # the editor saw the open warnings and sends it anyway


class WordPressOut(BaseModel):
    article: ArticleDetail
    created: bool  # False: it was already in WordPress, and nothing was changed there
    warnings: list[str]


@router.post("/{article_id}/wordpress", response_model=WordPressOut)
def send_to_wordpress(
    article_id: int, body: WordPressIn, db: Session = Depends(get_db), editor: str = Depends(require_user)
):
    """Save an approved story as a draft on potomac24.com (Posts > News AI Post). Publishing it is done there."""
    a = _get(db, article_id)
    if a.status != "approved":
        raise HTTPException(409, "Approve this story before sending it to WordPress.")
    risks = editorial.review_risks(a)
    if risks and not body.override:
        raise HTTPException(
            409, "This story has unresolved check warnings (" + ", ".join(risks) + "). Confirm to send it anyway."
        )
    try:
        res = wordpress_send.send(a, lambda url: _stored_picture(db, url) or image_edit.download(url))
    except wordpress_send.SendError as e:
        raise HTTPException(502 if wordpress_send.configured() else 409, str(e)) from e
    if risks:
        editorial.record_override(a, "send", risks, editor)
    db.commit()
    return {"article": _get(db, article_id), **res}


@router.get("/{article_id}/export", response_class=PlainTextResponse)
def export_article(article_id: int, format: str = "md", db: Session = Depends(get_db)):
    a = _get(db, article_id)
    credits = ", ".join(sorted({s.source.name for s in a.sources}))
    if format == "json":
        return PlainTextResponse(ArticleDetail.model_validate(a).model_dump_json(indent=2), media_type="application/json")
    if format == "pdf":
        name = f"{a.slug or 'article'}-{a.id}.pdf"[:120]
        return Response(
            pdf_export.article_pdf(a, load=lambda url: _stored_picture(db, url) or pdf_export._image(url)),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    lines = [f"# {a.headline}", ""]
    if a.dek:
        lines += [f"*{a.dek}*", ""]
    if a.image_url:
        lines += [f"![{a.headline}]({a.image_url})", f"<small>{a.image_credit or ''}</small>", ""]
    lines += [a.body_md, "", "---", f"Based on reporting from {credits}."]
    for s in a.sources:
        lines.append(f"- [{s.source.name}: {s.title}]({s.url})")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")
