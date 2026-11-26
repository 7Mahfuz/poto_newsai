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
from app.services import images, originality
from app.services.categories import normalize_category
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active

log = logging.getLogger(__name__)
MAX_SOURCES = 5
MAX_SOURCE_CHARS = 9000


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:120] or "article"


def extract_facts(db: Session, article: RawArticle) -> dict:
    if article.facts:
        return article.facts
    prompt = get_active(db, "facts")
    user = (
        f"OUTLET: {article.source.name}\nTITLE: {article.title}\n"
        f"PUBLISHED: {article.published_at or 'unknown'}\n\nARTICLE TEXT:\n{(article.text or '')[:MAX_SOURCE_CHARS]}"
    )
    facts, model = get_router().complete_json("facts", prompt.system, user)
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


def _clean_article(data: dict, valid_ids: set[int]) -> dict:
    fact_map = []
    for item in data.get("fact_map") or []:
        if isinstance(item, dict) and item.get("claim"):
            ids = [int(i) for i in item.get("source_ids") or [] if str(i).isdigit() and int(i) in valid_ids]
            fact_map.append({"claim": str(item["claim"]), "source_ids": ids})
    return {
        "headline": str(data.get("headline") or "Untitled").strip()[:480],
        "dek": data.get("dek"),
        "body_md": str(data.get("body_md") or "").strip(),
        "summary": data.get("summary"),
        "key_points": [str(k) for k in (data.get("key_points") or [])][:6],
        "category": normalize_category(data.get("category")),
        "tags": [str(t) for t in (data.get("tags") or [])][:8],
        "fact_map": fact_map,
    }


def write_article(db: Session, sources: list[RawArticle], *, style_note: str | None = None) -> tuple[dict, str, int]:
    prompt = get_active(db, "writer")
    user = "FACT SHEETS:\n\n" + _fact_sheets(sources)
    if style_note:
        user += f"\n\nEDITOR NOTE: {style_note}"
    data, model = get_router().complete_json("writer", prompt.system, user)
    if not data.get("body_md"):
        raise LLMError("Writer returned no body")
    return _clean_article(data, {a.id for a in sources}), model, prompt.version


def rewrite_article(
    db: Session, article: dict, sources: list[RawArticle], originality_detail: dict | None = None
) -> tuple[dict, str]:
    prompt = get_active(db, "rewrite")
    user = json.dumps(article, ensure_ascii=False)
    # Tell the model exactly which phrases were copied, so it fixes those instead of rewriting blindly.
    per_source = (originality_detail or {}).get("per_source") or {}
    runs = [r for v in per_source.values() for r in v.get("copied_runs") or []]
    if runs:
        user += "\n\nPHRASES COPIED FROM SOURCES (reword these):\n" + "\n".join(f"- {r}" for r in runs[:15])
    data, model = get_router().complete_json("rewrite", prompt.system, user)
    if not data.get("body_md"):
        return article, ""
    return _clean_article(data, {a.id for a in sources}), model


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


def image_candidates(db: Session, article: dict, sources: list[RawArticle]) -> list[dict]:
    queries: list[str] = []
    try:
        prompt = get_active(db, "image_keywords")
        user = f"HEADLINE: {article['headline']}\nSUMMARY: {article.get('summary') or ''}\nTAGS: {', '.join(article['tags'])}"
        data, _ = get_router().complete_json("image_keywords", prompt.system, user)
        queries = [str(q) for q in data.get("queries") or [] if q]
    except LLMError:
        pass
    if not queries:
        queries = article["tags"][:2] or [article["category"]]
    return images.find_candidates(queries, [a.image_url for a in sources if a.image_url])


def generate_for_cluster(
    db: Session,
    cluster: StoryCluster,
    *,
    style_note: str | None = None,
    existing: GeneratedArticle | None = None,
) -> GeneratedArticle:
    """Write a draft for the cluster. With `existing`, that draft is regenerated in place."""
    s = get_settings()
    sources = _pick_sources(cluster)
    if not sources:
        raise LLMError("Cluster has no extracted source text")
    for a in sources:
        extract_facts(db, a)

    article, model, prompt_version = write_article(db, sources, style_note=style_note)
    source_texts = {a.id: a.text or "" for a in sources}
    score, detail = originality.check(article["body_md"], source_texts)
    if 1 - score > s.originality_max_overlap:
        log.info("Cluster %s draft too close to a source (%.2f overlap), rewriting", cluster.id, 1 - score)
        try:
            article, rmodel = rewrite_article(db, article, sources, detail)
        except LLMError as e:
            # Keep the draft (it will be flagged) rather than failing the whole story: the editor can
            # still rewrite it from the Review screen.
            log.warning("Cluster %s rewrite failed, keeping flagged draft: %s", cluster.id, e)
            detail["rewrite_failed"] = str(e)[:300]
        else:
            model = f"{model} + rewrite {rmodel}" if rmodel else model
            score, detail = originality.check(article["body_md"], source_texts)
            detail["rewritten"] = True
    detail["flagged"] = (1 - score) > s.originality_max_overlap
    detail["threshold"] = s.originality_max_overlap  # what this draft was judged against (UI colours use it)

    checks = fact_check(db, article["body_md"], sources)
    candidates = image_candidates(db, article, sources)
    first_safe = next((c for c in candidates if c.get("safe")), None)

    fields = dict(
        cluster_id=cluster.id,
        headline=article["headline"],
        slug=slugify(article["headline"]),
        dek=article["dek"],
        body_md=article["body_md"],
        summary=article["summary"],
        key_points=article["key_points"],
        fact_map=article["fact_map"],
        category=article["category"],
        tags=article["tags"],
        image_url=first_safe["url"] if first_safe else None,
        image_credit=first_safe["credit"] if first_safe else None,
        image_candidates=candidates,
        originality_score=score,
        originality_detail=detail,
        fact_check=checks,
        model_used=model,
        prompt_version=prompt_version,
        status="draft",
    )
    if existing is not None:
        gen = existing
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
    cluster.status = "generated"
    db.commit()
    db.refresh(gen)
    return gen
