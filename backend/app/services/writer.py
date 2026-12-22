"""Story cluster -> original AI article draft.

1. facts:    each source article -> structured fact sheet (cached on the raw article)
2. writer:   fact sheets ONLY (never the outlets' prose) -> original article JSON
3. originality gate: 5-gram overlap vs every source; one automatic rewrite if too close
4. factcheck: every claim must trace back to a fact sheet
5. images:   copyright-safe candidates
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import GeneratedArticle, GeneratedArticleSource, RawArticle, StoryCluster
from app.services import images, news_card, originality, p24_categories, pubdate
from app.services import links as link_tools
from app.services import story_type as story_types
from app.services.categories import normalize_category
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active, house_system

log = logging.getLogger(__name__)
MAX_SOURCES = 5
MAX_SOURCE_CHARS = 9000
# A PDF report (an impact study): its summary, findings and background run longer than an article's.
MAX_DOCUMENT_CHARS = 24000
# An editor hand-picking articles ("build an article from these") may choose more than the automatic five.
MAX_COMPOSE_SOURCES = 8

# Writer instructions for each tone an editor can pick (regenerate and compose).
TONE_NOTES = {
    "neutral": None,
    "explanatory": "Explain the background and why it matters; add a short 'What it means' section.",
    "brief": "Keep it tight: 250-350 words.",
    "detailed": "Go deeper: 600-800 words with subheads.",
}


def style_note_for(tone: str, note: str | None) -> str | None:
    return " ".join(n for n in (TONE_NOTES.get(tone), (note or "").strip()) if n) or None


def word_range_note(min_words: int | None, max_words: int | None) -> str | None:
    """The editor's length for a rewrite, as the last line of the editor note (it wins over the prompt's, the tone's
    and the desk's lengths). Accuracy comes first: the writer is told to stop short rather than pad."""
    if min_words and max_words:
        want = f"between {min_words} and {max_words} words" if min_words != max_words else f"about {min_words} words"
    elif min_words:
        want = f"at least {min_words} words"
    elif max_words:
        want = f"at most {max_words} words"
    else:
        return None
    return (f"LENGTH: body_md must be {want} (count only body_md). This replaces any other length given above. "
            "Never add facts, quotes, numbers or background that are not in the fact sheets to reach it: if the facts "
            "run out, write shorter.")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:120] or "article"


# Added to the fact-sheet request when the source's publish time is unknown (feed and page metadata had none).
PUBLISHED_AT_ASK = (
    '\n\nALSO: this article\'s publish time is unknown. Add "published_at" to the JSON: when THIS article was '
    "published or posted, only if the text states it (a dateline, \"Published ...\", \"Posted ...\"), as ISO 8601 "
    "local time, e.g. 2026-12-09T15:20, or just the date, e.g. 2026-12-09, when no time is given. Not the date of an "
    "event in the story. Use null when the text does not say."
)


# Added to the fact-sheet request for a PDF report: its findings are the story, so all of them are wanted.
DOCUMENT_ASK = (
    "\n\nALSO: this source is a multi-page REPORT or document, not a news article. Extract its key findings in "
    "full, up to 30 facts: every headline figure (money, numbers of companies or people, jobs, economic impact, tax "
    "revenue, ratings) with exactly what it measures, the period it covers, who produced, published and funded it, "
    "what the program does and whom it serves, named example organizations, and background on the organization or "
    "program (when and how it started, who runs it). Skip methods, footnotes and tables of contents."
)


def extract_facts(db: Session, article: RawArticle) -> dict:
    if article.facts:
        return article.facts
    from app.services.extract import is_document

    prompt = get_active(db, "facts")
    document = is_document(article.text)
    limit = MAX_DOCUMENT_CHARS if document else MAX_SOURCE_CHARS
    user = (
        f"OUTLET: {article.source.name}\nTITLE: {article.title}\n"
        f"PUBLISHED: {article.published_at or 'unknown'}\n\nARTICLE TEXT:\n{(article.text or '')[:limit]}"
    )
    if document:
        user += DOCUMENT_ASK
    ask_date = not pubdate.has_time(article.published_at)
    if ask_date:
        user += PUBLISHED_AT_ASK
    facts, model = get_router().complete_json("facts", prompt.system, user)
    found = pubdate.parse_ai(facts.pop("published_at", None)) if ask_date else None
    article.published_at = pubdate.better(article.published_at, found)
    facts["_model"] = model
    article.facts = facts
    db.commit()
    return facts


def _fact_sheets(sources: list[RawArticle]) -> str:
    sheets = []
    for a in sources:
        f = {k: v for k, v in (a.facts or {}).items() if not k.startswith("_")}
        sheets.append(f"SOURCE {a.id} ({a.source.name}, {a.published_at or 'date unknown'}):\n{json.dumps(f, ensure_ascii=False)}")
    return "\n\n".join(sheets)


def _pick_sources(cluster: StoryCluster) -> list[RawArticle]:
    """One article per outlet (the longest), up to MAX_SOURCES outlets."""
    by_outlet: dict[int, RawArticle] = {}
    for a in cluster.articles:
        if not a.text:
            continue
        cur = by_outlet.get(a.source_id)
        if cur is None or len(a.text) > len(cur.text or ""):
            by_outlet[a.source_id] = a
    return sorted(by_outlet.values(), key=lambda a: len(a.text or ""), reverse=True)[:MAX_SOURCES]


# Some providers auto-link a URL that is already a link target: "[text]([https://a.org](https://a.org)https://a.org/x)".
_NESTED_LINK_TARGET = re.compile(r"\]\(\[[^\]]*\]\([^)\s]*\)(https?://[^\s)]+)\)")


def repair_links(body_md: str) -> str:
    """Undo provider auto-linking that breaks markdown links (the real URL is the last one in the target)."""
    return _NESTED_LINK_TARGET.sub(r"](\1)", body_md)


def _clean_article(data: dict, valid_ids: set[int]) -> dict:
    fact_map = []
    for item in data.get("fact_map") or []:
        if isinstance(item, dict) and item.get("claim"):
            ids = [int(i) for i in item.get("source_ids") or [] if str(i).isdigit() and int(i) in valid_ids]
            fact_map.append({"claim": str(item["claim"]), "source_ids": ids})
    return {
        "headline": str(data.get("headline") or "Untitled").strip()[:480],
        "dek": data.get("dek"),
        "body_md": repair_links(str(data.get("body_md") or "").strip()),
        "summary": data.get("summary"),
        "key_points": [str(k) for k in (data.get("key_points") or [])][:6],
        "category": normalize_category(data.get("category")),
        "tags": [str(t) for t in (data.get("tags") or [])][:8],
        "fact_map": fact_map,
        "p24_categories": [str(c) for c in data.get("p24_categories") or [] if isinstance(c, str)][:6],
    }


# Where a draft is filed on potomac24.com when the AI names no site category: from its general topic.
_P24_FROM_TOPIC = {
    "Business": "Business", "Technology": "Tech – AI", "Science": "Tech – AI",
    "Health": "Health", "World": "Global News", "Entertainment": "Arts & Culture",
}


def _p24_instruction(cats: list[dict]) -> str:
    return (
        "\n\nPOTOMAC24 CATEGORIES (the sections of potomac24.com, sub-categories as \"Parent > Child\"):\n"
        + p24_categories.prompt_list(cats)
        + '\n\nAlso return "p24_categories": 1-3 names copied exactly from POTOMAC24 CATEGORIES, the main one first. '
        'For a sub-category give only the part after ">", and prefer the most specific one that fits.'
    )


def file_on_site(article: dict, cats: list[dict]) -> list[str]:
    """The potomac24.com categories for a draft: the AI's choice, else one from its general topic."""
    chosen = p24_categories.normalize(article.get("p24_categories"), cats)
    if chosen:
        return chosen
    fallback = _P24_FROM_TOPIC.get(article.get("category") or "", "Community News")
    return p24_categories.normalize([fallback], cats) or p24_categories.normalize(["Community News"], cats)


def _action_instruction(links: list[dict]) -> str:
    """Tell the writer what readers can do: the links themselves go in a box added under the story."""
    if not links:
        return ""
    lines = "\n".join(f"- {link_tools.ACTION_LABEL[x['kind']]}: {link_tools.box_text(x)}" for x in links)
    return (
        "\n\nREADER ACTIONS (links found in the sources):\n" + lines + "\n"
        "Say in the story, where it fits (usually near the end), that readers can do this, with any deadline or "
        "date the fact sheets give. Do not write the web addresses: a \"" + link_tools.BOX_TITLE + "\" box with "
        "these links is added under the story."
    )


def write_article(
    db: Session,
    sources: list[RawArticle],
    *,
    style_note: str | None = None,
    prompt_key: str = "writer",
    previous: GeneratedArticle | None = None,
) -> tuple[dict, str, int]:
    prompt = get_active(db, prompt_key)
    user = "FACT SHEETS:\n\n" + _fact_sheets(sources)
    if previous is not None:
        # Without its link box: a fresh one is added after writing.
        old_body = link_tools.strip_action_box(previous.body_md)
        user = f"PUBLISHED VERSION:\nHEADLINE: {previous.headline}\nDEK: {previous.dek or ''}\n\n{old_body}\n\n" + user
    if style_note:
        user += f"\n\nEDITOR NOTE: {style_note}"
    user += _action_instruction(link_tools.story_action_links(sources))
    # The saved list (refreshed whenever the site is read), so writing a draft never waits on potomac24.com.
    cats, _ = p24_categories.load(db, live=False)
    user += _p24_instruction(cats)
    data, model = get_router().complete_json("writer", house_system(prompt.system), user)
    if not data.get("body_md"):
        raise LLMError("Writer returned no body")
    return _clean_article(data, {a.id for a in sources}), model, prompt.version


# Added to every originality rewrite: fresh wording must not blur who and what the story is about.
REWRITE_KEEP = (
    "KEEP: every name (organizations, programs, people, places), number and date exactly as the draft has them, and "
    "keep the organization and the subject named in the headline and the first sentence. Use plain news wording "
    "(\"more than\", not \"north of\" or \"upward of\"). Add nothing the draft does not say."
)


def rewrite_article(
    db: Session, article: dict, sources: list[RawArticle], originality_detail: dict | None = None,
    style_note: str | None = None,
) -> tuple[dict, str]:
    prompt = get_active(db, "rewrite")
    user = json.dumps(article, ensure_ascii=False) + "\n\n" + REWRITE_KEEP
    if style_note:  # the story's own instructions (a report story, never naming LinkedIn, ...) hold for the rewrite too
        user += f"\n\nEDITOR NOTE: {style_note}"
    # Tell the model exactly which phrases were copied, so it fixes those instead of rewriting blindly.
    per_source = (originality_detail or {}).get("per_source") or {}
    runs = [r for v in per_source.values() for r in v.get("copied_runs") or []]
    if runs:
        user += "\n\nPHRASES COPIED FROM SOURCES (reword these):\n" + "\n".join(f"- {r}" for r in runs[:15])
    data, model = get_router().complete_json("rewrite", house_system(prompt.system), user)
    if not data.get("body_md"):
        return article, ""
    return _clean_article(data, {a.id for a in sources}), model


POLISH_INSTRUCTIONS = {
    "shorter": "Cut it to about two thirds of its length.",
    "longer": "Make it about a third longer by explaining context and consequences already implied by the facts. Do not add new facts.",
    "simpler": "Rewrite in plain words for a general reader: short sentences, no jargon, explain acronyms on first use.",
    "formal": "Make the tone more formal and measured, like a wire-service report.",
    "tighten": "Tighten the prose: remove repetition and filler, fix grammar and Reuters style, keep the length roughly the same.",
}


def headline_options(db: Session, article: GeneratedArticle) -> list[dict]:
    prompt = get_active(db, "headlines")
    user = f"CURRENT HEADLINE: {article.headline}\nDEK: {article.dek or ''}\n\nARTICLE:\n{article.body_md}"
    data, _ = get_router().complete_json("headlines", house_system(prompt.system), user)
    out = []
    for o in data.get("options") or []:
        if isinstance(o, dict) and str(o.get("headline") or "").strip():
            out.append({
                "headline": str(o["headline"]).strip()[:120],
                "dek": str(o.get("dek") or "").strip() or None,
                "angle": str(o.get("angle") or "").strip() or None,
            })
    if not out:
        raise LLMError("The AI returned no headlines")
    return out[:6]


def polish_body(db: Session, body_md: str, action: str, note: str | None = None) -> dict:
    prompt = get_active(db, "polish")
    instruction = POLISH_INSTRUCTIONS[action] + (f" Also: {note}" if note else "")
    body_md, box = link_tools.split_action_box(body_md)  # the link box is kept word for word, not polished
    data, model = get_router().complete_json("polish", house_system(prompt.system), f"INSTRUCTION: {instruction}\n\nARTICLE BODY:\n{body_md}")
    text = str(data.get("body_md") or "").strip()
    if not text:
        raise LLMError("The AI returned an empty text")
    text = f"{link_tools.strip_action_box(text)}\n\n{box}" if box else text
    return {"body_md": text, "summary_of_changes": data.get("summary_of_changes"), "model": model}


def fact_check(db: Session, body_md: str, sources: list[RawArticle]) -> dict:
    prompt = get_active(db, "factcheck")
    user = f"ARTICLE:\n{body_md}\n\nFACT SHEETS:\n{_fact_sheets(sources)}"
    try:
        result, model = get_router().complete_json("factcheck", prompt.system, user)
        result["model"] = model
        if result.get("verdict") not in ("pass", "warn", "fail"):
            result["verdict"] = "warn"
        return result
    except LLMError as e:
        return {"verdict": "unknown", "unsupported": [], "notes": f"Fact check unavailable: {e}"}


def image_candidates(
    db: Session, article: dict, sources: list[RawArticle], provided: list[dict] | None = None
) -> list[dict]:
    """Real pictures first: photos the editor `provided` (uploaded with a transcript), every source's own photo
    (the post's picture, each combined page's), then free portraits of the public figures the story is about.
    Stock photos (the libraries' answers to keywords) only when the story has no real picture at all: they show
    nothing of the story, so they are never chosen on their own (default_image)."""
    queries: list[str] = []
    people: list[str] = []
    try:
        prompt = get_active(db, "image_keywords")
        user = f"HEADLINE: {article['headline']}\nSUMMARY: {article.get('summary') or ''}\nTAGS: {', '.join(article['tags'])}"
        data, _ = get_router().complete_json("image_keywords", prompt.system, user)
        queries = [str(q) for q in data.get("queries") or [] if q]
        # Only names the article itself contains: the AI must not bring in anyone else.
        text = f"{article['headline']} {article.get('summary') or ''} {article.get('body_md') or ''}".lower()
        people = [str(p).strip() for p in data.get("people") or [] if p and str(p).strip().lower() in text][:2]
    except LLMError:
        pass
    if not queries:
        queries = article["tags"][:2] or [article["category"]]
    seen = {p["url"] for p in provided or []}
    real = []
    for a in sources:
        if a.image_url and a.image_url not in seen:
            seen.add(a.image_url)
            real.append(images.source_candidate(a.image_url, a.source.name if a.source else None, a.url))
    found = images.find_candidates([] if real else queries, [], people)
    return (provided or []) + real + [c for c in found if c["url"] not in seen]


def card_label(categories: list[str] | None, fallback: str | None = None) -> str | None:
    """The label on the news card: the story's first Potomac24 category (Funding, Events, ...)."""
    first = next((c for c in categories or [] if c), None)
    return str(first) if first else (fallback or None)


def default_image(candidates: list[dict]) -> dict | None:
    """The image a new draft shows: the editor's own photo (or the one already published), else the story's own
    photo (a source's, credited, with a rights caution in Review), else a free portrait of the person it is about,
    else the Potomac24 news card. Never a stock photo or an AI picture: those only when the editor picks them."""
    for test in (
        lambda c: c.get("provider") in ("upload", "listing", "published"),
        lambda c: c.get("provider") == "source",
        lambda c: c.get("provider") == "congress" or bool(c.get("person")),
        lambda c: c.get("provider") == "card",
    ):
        hit = next((c for c in candidates if test(c)), None)
        if hit:
            return hit
    return None


def generate_for_cluster(
    db: Session,
    cluster: StoryCluster,
    *,
    style_note: str | None = None,
    existing: GeneratedArticle | None = None,
) -> GeneratedArticle:
    """Write a draft for the cluster. With `existing`, that draft is regenerated in place."""
    sources = _pick_sources(cluster)
    if not sources:
        raise LLMError("Cluster has no extracted source text")
    return generate_from_sources(db, sources, cluster=cluster, style_note=style_note, existing=existing)


def generate_from_sources(
    db: Session,
    sources: list[RawArticle],
    *,
    cluster: StoryCluster | None = None,
    style_note: str | None = None,
    existing: GeneratedArticle | None = None,
    writer_prompt: str = "writer",
    provided_images: list[dict] | None = None,
    previous: GeneratedArticle | None = None,
    story_type: str | None = None,
) -> GeneratedArticle:
    """Write a draft from exactly these source articles.

    `story_type` (news / event / funding / pitch) is the badge; without it a new draft's is guessed from its
    words and a rewritten draft keeps its own.

    With `cluster`, the draft belongs to that story and the story is marked generated. Without one (an
    editor combined hand-picked articles, possibly from several stories), the draft stands alone and is
    linked only to its sources; the stories those articles came from are left as they were."""
    s = get_settings()
    sources = [a for a in sources if a.text]
    if not sources:
        raise LLMError("None of the chosen articles has extracted text to write from")
    label = f"Cluster {cluster.id}" if cluster else "Composed draft"
    for a in sources:
        extract_facts(db, a)

    article, model, prompt_version = write_article(
        db, sources, style_note=style_note, prompt_key=writer_prompt, previous=previous
    )
    site_categories = file_on_site(article, p24_categories.load(db, live=False)[0])
    source_texts = {a.id: a.text or "" for a in sources}
    score, detail = originality.check(article["body_md"], source_texts)
    if 1 - score > s.originality_max_overlap:
        log.info("%s too close to a source (%.2f overlap), rewriting", label, 1 - score)
        try:
            article, rmodel = rewrite_article(db, article, sources, detail, style_note=style_note)
        except LLMError as e:
            # Keep the draft (it will be flagged) rather than failing the whole story: the editor can
            # still rewrite it from the Review screen.
            log.warning("%s rewrite failed, keeping flagged draft: %s", label, e)
            detail["rewrite_failed"] = str(e)[:300]
        else:
            model = f"{model} + rewrite {rmodel}" if rmodel else model
            score, detail = originality.check(article["body_md"], source_texts)
            detail["rewritten"] = True
    detail["flagged"] = (1 - score) > s.originality_max_overlap
    detail["threshold"] = s.originality_max_overlap  # what this draft was judged against (UI colours use it)

    checks = fact_check(db, article["body_md"], sources)
    # Apply / register / donate / volunteer / take-part links, highlighted at the end (after the checks, so
    # the box's link texts never count as copied wording or as claims).
    article["body_md"] = link_tools.with_action_box(article["body_md"], link_tools.story_action_links(sources))
    candidates = image_candidates(db, article, sources, provided_images)
    try:
        # The Potomac24 news card is always offered (no AI, instant). The Daily Desk redraws it with the
        # organization's logo when it files the draft.
        card = news_card.candidate(db, article["headline"], card_label(site_categories, article["category"]))
        real = sum(1 for c in candidates if not c.get("stock"))
        candidates = candidates[:real] + [card] + candidates[real:]
    except news_card.CardError as e:
        log.info("No news card: %s", e)
    chosen = default_image(candidates)

    fields = dict(
        cluster_id=cluster.id if cluster else None,
        headline=article["headline"],
        slug=slugify(article["headline"]),
        dek=article["dek"],
        body_md=article["body_md"],
        summary=article["summary"],
        key_points=article["key_points"],
        fact_map=article["fact_map"],
        category=article["category"],
        tags=article["tags"],
        # An editor's own filing survives a regenerate; a new draft takes the writer's.
        p24_categories=(existing.p24_categories if existing is not None and existing.p24_categories else site_categories),
        image_url=chosen["url"] if chosen else None,
        image_credit=chosen["credit"] if chosen else None,
        image_candidates=candidates,
        originality_score=score,
        originality_detail=detail,
        fact_check=checks,
        model_used=model,
        prompt_version=prompt_version,
        status="draft",
        story_type=story_type
        or (existing.story_type if existing is not None and existing.story_type else None)
        or story_types.guess(article["headline"], article["summary"], site_categories),
    )
    if existing is not None:
        gen = existing
        news_card.drop_uploads(db, [c for c in existing.image_candidates or [] if c.get("provider") == "card"])
        for k, v in fields.items():
            setattr(gen, k, v)
        gen.reviewed_at = None
        db.query(GeneratedArticleSource).filter_by(generated_article_id=gen.id).delete()
    else:
        gen = GeneratedArticle(**fields, created_at=datetime.now(timezone.utc))
        db.add(gen)
    db.flush()
    for a in sources:
        db.add(GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=a.id))
    if cluster is not None:
        cluster.status = "generated"
    db.commit()
    db.refresh(gen)
    return gen
