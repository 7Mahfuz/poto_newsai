import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_user
from app.config import get_settings
from app.db import get_db
from app.models import Prompt
from app.schemas import PromptIn, PromptOut
from app.services import claude, image_edit, provider_prefs, social_posts, websearch, mail, wordpress_send
from app.services.llm.openai_compat import GATEWAYS, model_choice
from app.services.llm.router import LABEL as LLM_LABEL
from app.services.llm.router import TIERS, default_order, get_router, key_status, tier_choice
from app.services.prompts_store import DEFAULT_PROMPTS, get_active, save_new_version

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_user)])


@router.get("/prompts", response_model=list[PromptOut])
def list_prompts(db: Session = Depends(get_db)):
    return [get_active(db, key) for key in DEFAULT_PROMPTS]


@router.get("/prompts/{key}/history", response_model=list[PromptOut])
def prompt_history(key: str, db: Session = Depends(get_db)):
    _check_key(key)
    return db.scalars(select(Prompt).where(Prompt.key == key).order_by(Prompt.version.desc())).all()


@router.put("/prompts/{key}", response_model=PromptOut)
def update_prompt(key: str, body: PromptIn, db: Session = Depends(get_db)):
    _check_key(key)
    return save_new_version(db, key, body.system)


@router.post("/prompts/{key}/reset", response_model=PromptOut)
def reset_prompt(key: str, db: Session = Depends(get_db)):
    _check_key(key)
    return save_new_version(db, key, DEFAULT_PROMPTS[key])


@router.get("/apify")
def apify_tokens():
    """Ask Apify about each token in APIFY_TOKEN: working, refused (expired or revoked), used up (no credit left
    this month) or unreachable, with this month's usage. The tokens themselves are never returned."""
    statuses = social_posts.tokens_status()
    return {"tokens": statuses, "summary": social_posts.summary(statuses)}


@router.get("/web-search")
def web_search_status(db: Session = Depends(get_db)):
    """The web search providers in the order they're asked, which are on and what each needs (no keys returned)."""
    return _web_search_view(db)


def _web_search_view(db: Session) -> dict:
    return {"providers": websearch.status(), "customized": bool(provider_prefs.read(db, "search"))}


class WebSearchChoice(BaseModel):
    order: list[str] = Field(max_length=20)  # every provider, first asked first
    on: dict[str, bool] = Field(max_length=20)  # switched on (true) or off (false), by provider


@router.put("/web-search")
def save_web_search(body: WebSearchChoice, db: Session = Depends(get_db)):
    """Save the order of the web searches and which are switched on. Takes effect at once."""
    unknown = [p for p in [*body.order, *body.on] if p not in websearch.PROVIDERS]
    if unknown:
        raise HTTPException(404, f"Unknown search provider: {unknown[0]}")
    order = list(dict.fromkeys(body.order))
    order += [p for p in websearch.PROVIDERS if p not in order]
    on = {p: bool(body.on.get(p, websearch.default_on(p))) for p in websearch.PROVIDERS}
    if not any(on[p] and websearch.ready(p) for p in websearch.PROVIDERS):
        raise HTTPException(409, "Keep at least one web search switched on, or stories can't be looked up on other sites.")
    provider_prefs.put(db, "search", {"order": order, "on": on})
    return _web_search_view(db)


@router.post("/web-search/reset")
def reset_web_search(db: Session = Depends(get_db)):
    """Forget the saved choice: the order and switches from .env apply again."""
    provider_prefs.put(db, "search", None)
    return _web_search_view(db)


# ---- AI provider order ------------------------------------------------------------------------------------------
def _ai_view(db: Session) -> dict:
    prefs = provider_prefs.read(db, "ai")
    live = get_router().providers
    tiers = []
    for tier, info in TIERS.items():
        order, off = tier_choice(tier, prefs)
        tiers.append({
            "key": tier, "title": info["title"], "description": info["description"], "customized": bool(prefs.get(tier)),
            "providers": [{"key": p, "name": LLM_LABEL[p], "ready": bool(live.get(p) and live[p].available()), "on": p not in off}
                          for p in order],
        })
    return {"tiers": tiers}


class AiChoice(BaseModel):
    order: list[str] = Field(max_length=20)  # every provider, asked first to last
    off: list[str] = Field(default_factory=list, max_length=20)  # switched off


@router.get("/ai-order")
def ai_order(db: Session = Depends(get_db)):
    """Which AI provider is asked first, for each kind of task, and which are switched off (no keys returned)."""
    return _ai_view(db)


@router.put("/ai-order/{tier}")
def save_ai_order(tier: str, body: AiChoice, db: Session = Depends(get_db)):
    """Save the order for one kind of task. Takes effect at once, also for jobs already waiting."""
    if tier not in TIERS:
        raise HTTPException(404, "Unknown kind of task")
    known = default_order(tier)
    unknown = [p for p in [*body.order, *body.off] if p not in known]
    if unknown:
        raise HTTPException(404, f"Unknown AI provider: {unknown[0]}")
    order = list(dict.fromkeys(body.order))
    order += [p for p in known if p not in order]
    off = [p for p in dict.fromkeys(body.off)]
    if all(p in off for p in known):
        raise HTTPException(409, "Keep at least one AI provider switched on, or nothing can be written.")
    prefs = dict(provider_prefs.read(db, "ai"))
    prefs[tier] = {"order": order, "off": off}
    provider_prefs.put(db, "ai", prefs)
    return _ai_view(db)


@router.post("/ai-order/{tier}/reset")
def reset_ai_order(tier: str, db: Session = Depends(get_db)):
    """Go back to the built-in order for this kind of task (every provider on)."""
    if tier not in TIERS:
        raise HTTPException(404, "Unknown kind of task")
    prefs = dict(provider_prefs.read(db, "ai"))
    prefs.pop(tier, None)
    provider_prefs.put(db, "ai", prefs or None)
    return _ai_view(db)


# ---- Models inside each free gateway ----------------------------------------------------------------------------
# A model name as the gateways write them: "glm-5.3-flash", "muse-ember-1.1:free", "meta/muse-ember-1.1:free".
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,119}$")


def _gateway(provider: str):
    if provider not in GATEWAYS:
        raise HTTPException(404, "This AI provider has no model list to order")
    return get_router().providers[provider]


def _models_view(db: Session) -> dict:
    prefs = provider_prefs.read(db, "models")
    live = get_router().providers
    tiers = []
    for tier, info in TIERS.items():
        providers = []
        for p in GATEWAYS:
            gw = live[p]
            defaults = gw.default_models(tier)
            choice = model_choice(p, tier, defaults, prefs)
            providers.append({
                "key": p, "name": LLM_LABEL[p], "ready": gw.available(), "customized": choice["customized"],
                "models": [{"id": m, "on": m not in choice["off"], "added": m in choice["added"]} for m in choice["order"]],
            })
        tiers.append({"key": tier, "title": info["title"], "providers": providers})
    return {"tiers": tiers}


class ModelChoice(BaseModel):
    order: list[str] = Field(max_length=40)  # every model, the .env ones and the added ones, tried first to last
    off: list[str] = Field(default_factory=list, max_length=40)


@router.get("/ai-models")
def ai_models(db: Session = Depends(get_db)):
    """The models tried inside each free gateway, per kind of task, in order, and which are switched off."""
    return _models_view(db)


@router.put("/ai-models/{tier}/{provider}")
def save_ai_models(tier: str, provider: str, body: ModelChoice, db: Session = Depends(get_db)):
    """Save one gateway's model order for one kind of task. Names not in .env are kept as added models."""
    if tier not in TIERS:
        raise HTTPException(404, "Unknown kind of task")
    defaults = _gateway(provider).default_models(tier)
    order = [m.strip() for m in body.order]
    bad = [m for m in order if not _MODEL_NAME.match(m)]
    if bad:
        raise HTTPException(422, f"\"{bad[0][:60]}\" isn't a model name. Use letters, numbers and . _ : / @ + - only.")
    order = list(dict.fromkeys(order))
    order += [m for m in defaults if m not in order]
    off = [m for m in dict.fromkeys(m.strip() for m in body.off) if m in order]
    if all(m in off for m in order):
        raise HTTPException(409, "Keep at least one model switched on, or switch the whole provider off in the AI order.")
    prefs = dict(provider_prefs.read(db, "models"))
    tier_prefs = dict(prefs.get(tier) or {})
    tier_prefs[provider] = {"order": order, "off": off, "added": [m for m in order if m not in defaults]}
    prefs[tier] = tier_prefs
    provider_prefs.put(db, "models", prefs)
    return _models_view(db)


@router.post("/ai-models/{tier}/{provider}/reset")
def reset_ai_models(tier: str, provider: str, db: Session = Depends(get_db)):
    """Back to the .env models for this gateway and kind of task (added models are forgotten)."""
    if tier not in TIERS:
        raise HTTPException(404, "Unknown kind of task")
    _gateway(provider)
    prefs = dict(provider_prefs.read(db, "models"))
    tier_prefs = dict(prefs.get(tier) or {})
    tier_prefs.pop(provider, None)
    if tier_prefs:
        prefs[tier] = tier_prefs
    else:
        prefs.pop(tier, None)
    provider_prefs.put(db, "models", prefs or None)
    return _models_view(db)


class ModelTest(BaseModel):
    provider: str
    model: str = Field(min_length=1, max_length=120)


@router.post("/ai-models/test")
def test_ai_model(body: ModelTest):
    """Ask one model of one gateway a tiny question, to see whether it answers right now (uses one request of quota)."""
    gw = _gateway(body.provider)
    model = body.model.strip()
    if not _MODEL_NAME.match(model):
        raise HTTPException(422, "That isn't a model name.")
    if not gw.available():
        return {"ok": False, "model": model, "seconds": 0, "error": f"No {LLM_LABEL[body.provider]} key is set on the server."}
    start = time.monotonic()
    try:
        answer = gw.try_model(model, "You are a test. Answer in at most five words.", "Say: the model works.")
    except Exception as e:  # noqa: BLE001 - shown to the editor as the test result
        return {"ok": False, "model": model, "seconds": round(time.monotonic() - start, 1), "error": str(e)[:400]}
    return {"ok": True, "model": gw.last_model or model, "seconds": round(time.monotonic() - start, 1), "answer": answer.strip()[:200]}


class WebSearchTest(BaseModel):
    query: str = Field(min_length=3, max_length=200)
    provider: str | None = None  # one provider only; all that are on when empty


@router.post("/web-search/test")
def web_search_test(body: WebSearchTest):
    """Try a search, to see which providers work (a new key, a SearXNG server). Nothing is saved."""
    if body.provider and body.provider not in websearch.PROVIDERS:
        raise HTTPException(404, "Unknown search provider")
    if body.provider and not websearch.configured(body.provider):
        why = "switched on" if websearch.ready(body.provider) else "set up (its key or server is missing in .env)"
        raise HTTPException(409, f"{websearch.LABEL[body.provider]} is not {why}.")
    res = websearch.search(body.query, [body.provider] if body.provider else None)
    return {**res, "hits": [h.as_dict() for h in res["hits"]]}


class ClaudePrefsIn(BaseModel):
    monthly_limit: float | None = Field(None, ge=0, le=1000)
    model: str | None = Field(None, max_length=60)
    features: dict[str, bool] | None = None  # switch Claude features on or off (claude.SWITCHES keys)
    effort: str | None = Field(None, max_length=10)  # default effort: low | medium | high | xhigh | max | auto
    feature_prefs: dict[str, dict[str, str | None]] | None = None  # {feature: {"model"?, "effort"?}}; "" = default


@router.get("/claude")
def claude_status(db: Session = Depends(get_db)):
    """Claude (paid): set up or not, the model, this month's and today's estimated spend by feature, the monthly
    limit and the latest calls."""
    return claude.status(db)


@router.put("/claude")
def claude_save(body: ClaudePrefsIn, db: Session = Depends(get_db)):
    try:
        claude.save_preferences(db, limit=body.monthly_limit, model_id=body.model, features=body.features,
                                effort_id=body.effort, feature_prefs=body.feature_prefs)
    except claude.ClaudeError as e:
        raise HTTPException(422, str(e)) from e
    return claude.status(db)


@router.post("/claude/test")
def claude_test(db: Session = Depends(get_db)):
    """A one-line answer from Claude (about $0.001), to show the key works."""
    try:
        return claude.test_call(db)
    except claude.ClaudeUnavailable as e:
        raise HTTPException(409, str(e)) from e
    except claude.ClaudeError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/config")
def config_view():
    s = get_settings()
    return {
        "models": {
            "gemini_web": s.gemini_web_model,
            "gemini": s.gemini_model,
            "gemini_embedding": s.gemini_embedding_model,
            "groq_fast": s.groq_model_fast,
            "groq_smart": s.groq_model_smart,
            # tried in this order (the editor's choice from Settings, else .env)
            **{p: " → ".join(get_router().providers[p].models_for("smart")) for p in GATEWAYS},
        },
        "keys": {
            "gemini_web": bool(s.gemini_web_url and s.gemini_web_key),
            "gemini": bool(s.gemini_keys),
            "groq": bool(s.groq_keys),
            "freemodel": bool(s.freemodel_keys),
            "bynara": bool(s.bynara_keys),
            "tokenharbor": bool(s.tokenharbor_keys),
            "openrouter": bool(s.openrouter_keys),
            "pexels": bool(s.pexels_api_key),
            "unsplash": bool(s.unsplash_access_key),
            "ai_image_edit": bool(s.cloudflare_pairs),
            "apify": bool(s.apify_tokens),
            "youtube": bool(s.youtube_api_key),
            "newsletter": bool(s.newsletter_imap_host and s.newsletter_imap_user and s.newsletter_imap_password),
            "wikimedia": bool(s.bot_contact),
            "email": mail.configured(),
            "wordpress": wordpress_send.configured(),
            "openverse": True,  # no key: Openverse pictures and official Congress portraits
            "github_actions": bool(s.github_token and s.github_repo),
        },
        # How many keys each provider rotates through, and per-key usage since the server started.
        "key_counts": {
            "gemini_web": int(bool(s.gemini_web_url and s.gemini_web_key)),
            "gemini": len(s.gemini_keys),
            "groq": len(s.groq_keys),
            "freemodel": len(s.freemodel_keys),
            "bynara": len(s.bynara_keys),
            "tokenharbor": len(s.tokenharbor_keys),
            "openrouter": len(s.openrouter_keys),
            "cloudflare": len(s.cloudflare_pairs),
            "apify": len(s.apify_tokens),
        },
        "key_usage": {**key_status(), "cloudflare": image_edit.pool_status()},
        "pipeline": {
            "max_items_per_source": s.max_items_per_source,
            "max_clusters_per_run": s.max_clusters_per_run,
            "cluster_similarity": s.cluster_similarity,
            "cluster_window_hours": s.cluster_window_hours,
            "single_source_after_hours": s.single_source_after_hours,
            "originality_max_overlap": s.originality_max_overlap,
            "gemini_rpm": s.gemini_rpm,
            "groq_rpm": s.groq_rpm,
            "freemodel_rpm": s.freemodel_rpm,
            "bynara_rpm": s.bynara_rpm,
            "tokenharbor_rpm": s.tokenharbor_rpm,
            "openrouter_rpm": s.openrouter_rpm,
        },
    }


def _check_key(key: str) -> None:
    if key not in DEFAULT_PROMPTS:
        raise HTTPException(404, "Unknown prompt")
