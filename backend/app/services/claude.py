"""Claude (Anthropic's paid API): web research for a story, reading its pictures, and writing and checking the
prompts for AI pictures. Optional: without ANTHROPIC_API_KEY nothing here runs and the app works as before.

Every call is recorded (models.ClaudeUsage) with its tokens, web searches and estimated cost at list prices, so
Settings can show the spend. When this month's spend reaches the editors' limit, calls stop (ClaudeUnavailable)
until the next month or a higher limit, and the free AI carries on. The Claude Console has the official bill.

Research uses the basic web tools (web_search_20250305, web_fetch_20250910): they cite the page behind each
sentence and used about a third fewer tokens than the newer ones in a test (2026-12-23).
"""

from __future__ import annotations

import base64
import io
import logging
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, ClaudeUsage, GeneratedArticle, RawArticle, Source

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")

# $ per million tokens: input, output, 5-minute cache write, cache read (platform.claude.com pricing, 2026-12-23).
MODELS: dict[str, dict] = {
    "claude-opus-5-5": {"name": "Claude Opus 5.5", "note": "Most accurate", "prices": (4.00, 20.00, 5.00, 0.20)},
    "claude-sonnet-5-5": {"name": "Claude Sonnet 5.5", "note": "About half the price", "prices": (2.00, 10.00, 2.50, 0.10)},
    "claude-haiku-5-5": {"name": "Claude Haiku 5.5", "note": "Cheapest, less careful", "prices": (0.10, 0.50, 0.125, 0.01)},
}
DEFAULT_MODEL = "claude-opus-5-5"
# A refusal can be re-run on another model (server-side fallback); one we don't list is priced as an older Opus.
UNKNOWN_PRICES = (5.00, 25.00, 6.25, 0.50)
SEARCH_PRICE = 0.01  # $10 per 1,000 web searches; reading pages costs only their tokens
DEFAULT_LIMIT = 20.0
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_FALLBACK = {"claude-haiku-5-5"}  # Haiku 5.5 refusals have no server-side fallback

# What editors can switch on or off in Settings > Claude: label, what it does, on until switched off?, group.
# "tools": Claude-only buttons (charged only when an editor clicks). "ai": jobs the free AI does today; switched on,
# they try Claude first and fall back to the free AI when Claude fails, is off or the monthly limit is used up.
# The ai jobs start off. Whatever is switched on, automatic news never uses Claude (free_ai_only below).
SWITCHES: dict[str, dict] = {
    "research": {"label": "Web research", "group": "tools", "default": True,
                 "hint": "Review: Research the web. Claude searches the story and reads up to 4 pages (about $0.25-0.50 with Opus)."},
    "read_pictures": {"label": "Read the pictures", "group": "tools", "default": True,
                      "hint": "Review: Claude reads the text in the story's photos and flyers, and writes their alt text (about 1 cent)."},
    "picture_prompt": {"label": "Write picture descriptions", "group": "tools", "default": True,
                       "hint": "New AI picture: Write it with Claude, from the story and its photos (about 1 cent)."},
    "picture_check": {"label": "Check new AI pictures", "group": "tools", "default": True,
                      "hint": "New AI picture: Claude checks it and has it drawn once more when something is wrong (1-3 cents)."},
    "write": {"label": "Write and rewrite drafts", "group": "ai", "default": False,
              "hint": "Every story writer (desk, composed, transcripts, funding, events, Scoop Radar, updates) and the "
                      "originality rewrite. About $0.05-0.10 a draft with Opus."},
    "facts": {"label": "Read source articles", "group": "ai", "default": False,
              "hint": "The fact sheet of every source a draft is written from (runs for each source). About 1-3 cents each."},
    "factcheck": {"label": "Fact check", "group": "ai", "default": False,
                  "hint": "Checks every new or rewritten draft against its sources, and Re-run checks. About 2-4 cents each."},
    "edit": {"label": "Headline ideas and quick edits", "group": "ai", "default": False,
             "hint": "Review: Suggest headlines, and Shorter / Longer / Simpler / Formal / Tighten. About 1-3 cents each."},
    "transcripts": {"label": "Transcripts", "group": "ai", "default": False,
                    "hint": "Record & transcribe: clean up a transcript, and edits asked in your own words. Long transcripts cost more."},
    "social": {"label": "Social pack", "group": "ai", "default": False,
               "hint": "LinkedIn post, X thread, newsletter blurb and Instagram slides from a story. About 2-4 cents each."},
    "listings": {"label": "Funding, pitch and event pages", "group": "ai", "default": False,
                 "hint": "Reads funding, pitch competition and event pages, and screens listed events. Runs in scans: about 1 cent a page."},
    "desk": {"label": "Filing and same-story checks", "group": "ai", "default": False,
             "hint": "Files drafts under categories, picture searches, and the same-story check of social posts, for news you fetch yourself."},
    "workspace": {"label": "Workspace assistant", "group": "ai", "default": False,
                  "hint": "Workspace chat, speakers and quotes, and reading pictures and scanned PDFs you attach. Long material costs more."},
    "ecosystem": {"label": "Ecosystem Map", "group": "ai", "default": False,
                  "hint": "Reading stories into the map and Ask the ecosystem. Building the map reads many stories at once."},
    "live": {"label": "Live Event Desk", "group": "ai", "default": False,
             "hint": "Flags moments in the live transcript every minute or two while an event runs: adds up over a long event."},
    "magazine": {"label": "Magazine cover", "group": "ai", "default": False,
                 "hint": "Magazine: design a cover from your description. About 2-5 cents each."},
}
# The router's AI jobs (llm/router.ROUTES) under each switch.
TASK_SWITCH: dict[str, str] = {
    "writer": "write", "rewrite": "write", "facts": "facts", "factcheck": "factcheck",
    "headlines": "edit", "polish": "edit", "transcript_polish": "transcripts", "transcript_revise": "transcripts",
    "social_pack": "social", "opportunity_extract": "listings", "event_extract": "listings", "event_filter": "listings",
    "desk_tags": "desk", "image_keywords": "desk", "same_story": "desk", "news_check": "desk", "general_check": "desk", "general_brief": "desk", "workspace_chat": "workspace",
    "workspace_extract": "workspace", "graph_extract": "ecosystem", "ecosystem_ask": "ecosystem",
    "live_moments": "live", "cover_design": "magazine",
}
FEATURES = {**{k: v["label"] for k, v in SWITCHES.items()}, "test": "Test"}

# Sources Claude adds to a draft: research notes and the text read from its pictures.
NOTE_URL = "internal://claude"
NOTE_SOURCE_NAME = "Claude notes"

MAX_PICTURES = 4
PICTURE_EDGE = 1568  # longest side sent to Claude: larger pictures only cost more tokens


class ClaudeError(Exception):
    """A plain-language reason a Claude call didn't work."""


class ClaudeUnavailable(ClaudeError):
    """Claude isn't set up, or this month's limit is used up."""


# --- settings, spend and limit ------------------------------------------------------------------------------------


_free_only: ContextVar[bool] = ContextVar("claude_free_only", default=False)


@contextmanager
def free_ai_only():
    """No paid Claude call inside this block, whatever is switched on. For automatic news (owner, 2026-12-24): Claude
    is only for news an editor fetches and drafts an editor asks for. Holds for this thread, not for ones it starts."""
    token = _free_only.set(True)
    try:
        yield
    finally:
        _free_only.reset(token)


def configured() -> bool:
    return bool(get_settings().anthropic_api_key)


def _setting(db: Session, key: str):
    row = db.get(AppSetting, key)
    return row.value if row is not None else None


def _save_setting(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


# How hard Claude thinks before answering (output_config.effort): more effort, more careful and more output tokens.
EFFORTS: dict[str, dict] = {
    "low": {"name": "Low", "note": "Quickest and cheapest; fine for simple reading and sorting"},
    "medium": {"name": "Medium", "note": "Balanced: careful enough for most writing"},
    "high": {"name": "High", "note": "More careful; costs more"},
    "xhigh": {"name": "Extra high", "note": "Very careful; costs noticeably more"},
    "max": {"name": "Max", "note": "Most careful; slowest and most expensive"},
}


def _feature_prefs(db: Session) -> dict[str, dict]:
    saved = _setting(db, "claude_feature_prefs")
    return saved if isinstance(saved, dict) else {}


def model(db: Session, feature: str | None = None) -> str:
    """The model for a feature: its own choice in Settings, else the default model (Settings, then .env)."""
    own = _feature_prefs(db).get(feature or "", {}).get("model")
    if own in MODELS:
        return own
    chosen = _setting(db, "claude_model")
    if chosen in MODELS:
        return chosen
    env = get_settings().claude_model
    return env if env in MODELS else DEFAULT_MODEL


def effort(db: Session, feature: str | None, built_in: str | None) -> str | None:
    """The effort for a feature: its own choice, else the default effort, else (Automatic) the job's built-in one."""
    own = _feature_prefs(db).get(feature or "", {}).get("effort")
    if own in EFFORTS:
        return own
    chosen = _setting(db, "claude_effort")
    return chosen if chosen in EFFORTS else built_in


def monthly_limit(db: Session) -> float:
    value = _setting(db, "claude_monthly_limit")
    try:
        return max(0.0, float(value)) if value is not None else DEFAULT_LIMIT
    except (TypeError, ValueError):
        return DEFAULT_LIMIT


def switches(db: Session) -> dict[str, bool]:
    saved = _setting(db, "claude_features")
    saved = saved if isinstance(saved, dict) else {}
    return {k: bool(saved.get(k, v["default"])) for k, v in SWITCHES.items()}


def save_preferences(db: Session, *, limit: float | None = None, model_id: str | None = None,
                     features: dict[str, bool] | None = None, effort_id: str | None = None,
                     feature_prefs: dict[str, dict] | None = None) -> None:
    """effort_id "auto": each job's own effort. feature_prefs {feature: {"model"?, "effort"?}}: "" or None for the
    default; keys left out keep their choice."""
    if effort_id is not None:
        if effort_id != "auto" and effort_id not in EFFORTS:
            raise ClaudeError(f"Unknown effort level: {effort_id}.")
        _save_setting(db, "claude_effort", None if effort_id == "auto" else effort_id)
    if feature_prefs:
        prefs = {k: dict(v) for k, v in _feature_prefs(db).items()}
        for feature, choice in feature_prefs.items():
            if feature not in SWITCHES:
                raise ClaudeError(f"Unknown Claude feature: {feature}.")
            for field, allowed in (("model", MODELS), ("effort", EFFORTS)):
                if field not in choice:
                    continue
                value = choice[field] or None
                if value is not None and value not in allowed:
                    raise ClaudeError(f"Unknown {field} for {SWITCHES[feature]['label']}: {value}.")
                prefs.setdefault(feature, {})[field] = value
        _save_setting(db, "claude_feature_prefs", prefs)
    if features:
        unknown = [k for k in features if k not in SWITCHES]
        if unknown:
            raise ClaudeError(f"Unknown Claude feature: {', '.join(unknown)}.")
        _save_setting(db, "claude_features", {**switches(db), **{k: bool(v) for k, v in features.items()}})
        _cache.clear()
    if limit is not None:
        _save_setting(db, "claude_monthly_limit", round(float(limit), 2))
    if model_id is not None:
        if model_id not in MODELS:
            raise ClaudeError(f"Unknown Claude model: {model_id}.")
        _save_setting(db, "claude_model", model_id)
    db.commit()


def _month_start(now: datetime) -> datetime:
    local = now.astimezone(ET)
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def _day_start(now: datetime) -> datetime:
    return now.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def _next_month(now: datetime) -> str:
    local = now.astimezone(ET)
    first = local.replace(year=local.year + (local.month == 12), month=local.month % 12 + 1, day=1)
    return f"{first:%b} 1"


def spent(db: Session, since: datetime) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(ClaudeUsage.cost), 0.0)).where(ClaudeUsage.at >= since)) or 0.0)


def feature_reason(db: Session, feature: str) -> str | None:
    """Why this Claude feature can't be used right now (switched off in Settings, or Claude itself can't be used)."""
    if _free_only.get():
        return "Automatic news uses the free AI only."
    if feature in SWITCHES and not switches(db)[feature]:
        return f"{SWITCHES[feature]['label']} with Claude is switched off in Settings > Claude."
    return blocked_reason(db)


def blocked_reason(db: Session, now: datetime | None = None) -> str | None:
    """Why Claude can't be used right now, in plain words; None when it can."""
    if not configured():
        return "Claude isn't set up: add ANTHROPIC_API_KEY to the server's .env file."
    now = now or datetime.now(timezone.utc)
    limit = monthly_limit(db)
    used = spent(db, _month_start(now))
    if used >= limit:
        return (f"This month's Claude limit is used up (${used:.2f} of ${limit:.2f}). Raise it in Settings > Claude, "
                f"or wait until {_next_month(now)}.")
    return None


def status(db: Session, now: datetime | None = None) -> dict:
    """Settings > Claude: set up or not, the model, this month's and today's estimated spend (by feature), the
    limit and the latest calls."""
    now = now or datetime.now(timezone.utc)
    month, day = _month_start(now), _day_start(now)
    rows = db.execute(
        select(ClaudeUsage.feature, func.count(), func.coalesce(func.sum(ClaudeUsage.cost), 0.0),
               func.coalesce(func.sum(ClaudeUsage.web_searches), 0))
        .where(ClaudeUsage.at >= month).group_by(ClaudeUsage.feature)
    ).all()
    recent = db.scalars(select(ClaudeUsage).order_by(ClaudeUsage.at.desc()).limit(12)).all()
    used = spent(db, month)
    limit = monthly_limit(db)
    prefs = _feature_prefs(db)
    return {
        "configured": configured(),
        "model": model(db),
        "effort": _setting(db, "claude_effort") if _setting(db, "claude_effort") in EFFORTS else "auto",
        "efforts": [{"id": k, "name": v["name"], "note": v["note"]} for k, v in EFFORTS.items()],
        "models": [{"id": k, "name": v["name"], "note": v["note"], "input": v["prices"][0], "output": v["prices"][1]}
                   for k, v in MODELS.items()],
        "limit": limit,
        "month_spent": round(used, 4),
        "today_spent": round(spent(db, day), 4),
        "blocked": blocked_reason(db, now),
        "by_feature": [{"feature": f, "label": FEATURES.get(f, f), "calls": n, "cost": round(float(c), 4), "searches": int(s)}
                       for f, n, c, s in sorted(rows, key=lambda r: -float(r[2]))],
        "recent": [{"at": r.at.isoformat() if r.at else None, "feature": r.feature, "label": FEATURES.get(r.feature, r.feature),
                    "model": r.model, "article_id": r.article_id, "cost": round(r.cost, 4), "tokens_in": r.input_tokens,
                    "tokens_out": r.output_tokens, "searches": r.web_searches, "ok": r.ok, "note": r.note} for r in recent],
        "search_price": SEARCH_PRICE,
        "features": [{"key": k, "label": v["label"], "hint": v["hint"], "group": v["group"], "on": on,
                      "model": prefs.get(k, {}).get("model") if prefs.get(k, {}).get("model") in MODELS else None,
                      "effort": prefs.get(k, {}).get("effort") if prefs.get(k, {}).get("effort") in EFFORTS else None}
                     for (k, v), on in zip(SWITCHES.items(), switches(db).values())],
    }


def cost_of(model_id: str, usage: dict) -> float:
    i, o, cw, cr = MODELS.get(model_id, {}).get("prices", UNKNOWN_PRICES)
    return (usage["input"] * i + usage["output"] * o + usage["cache_write"] * cw + usage["cache_read"] * cr) / 1_000_000 \
        + usage["searches"] * SEARCH_PRICE


def _record(db: Session, feature: str, model_id: str, usage: dict, article_id: int | None, ok: bool,
            note: str | None = None) -> float:
    cost = cost_of(model_id, usage)
    db.add(ClaudeUsage(
        feature=feature, model=model_id[:60], article_id=article_id, input_tokens=usage["input"],
        output_tokens=usage["output"], cache_write_tokens=usage["cache_write"], cache_read_tokens=usage["cache_read"],
        web_searches=usage["searches"], web_fetches=usage["fetches"], cost=round(cost, 6), ok=ok,
        note=(note or "")[:300] or None,
    ))
    db.commit()
    return cost


# --- calling Claude -------------------------------------------------------------------------------------------------


def _client():
    import anthropic

    return anthropic.Anthropic(api_key=get_settings().anthropic_api_key, max_retries=2, timeout=300.0)


def _add_usage(total: dict, response) -> None:
    u = getattr(response, "usage", None)
    if u is None:
        return
    total["input"] += getattr(u, "input_tokens", 0) or 0
    total["output"] += getattr(u, "output_tokens", 0) or 0
    total["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
    total["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
    tools = getattr(u, "server_tool_use", None)
    if tools is not None:
        total["searches"] += getattr(tools, "web_search_requests", 0) or 0
        total["fetches"] += getattr(tools, "web_fetch_requests", 0) or 0


def _friendly(e: Exception) -> str:
    import anthropic

    if isinstance(e, anthropic.AuthenticationError):
        return "The Claude key was refused. Check ANTHROPIC_API_KEY in the server's .env file (pasted in full, no quotes)."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "The Claude key isn't allowed to do this. Check the key's workspace in the Claude Console."
    if isinstance(e, anthropic.RateLimitError):
        return "Claude is busy for this account right now. Try again in a minute."
    if isinstance(e, anthropic.BadRequestError):
        msg = str(getattr(e, "message", e))
        if "credit balance" in msg.lower():
            return "The Claude account is out of credit. Add funds in the Claude Console (Billing)."
        return f"Claude couldn't take this request: {msg[:200]}"
    if isinstance(e, anthropic.APIStatusError):
        return f"Claude had a problem on its side ({e.status_code}). Try again in a few minutes."
    if isinstance(e, anthropic.APIConnectionError):
        return "Couldn't reach Claude (network). Try again."
    return f"Claude didn't answer ({type(e).__name__})."


def create(db: Session, feature: str, *, article_id: int | None = None, max_resumes: int = 4, **params):
    """One Claude request (the server's own web-tool loop resumed when it pauses), recorded with its cost.
    Returns (message, cost, usage): usage adds up every round (tokens, "searches", "fetches"). Raises
    ClaudeUnavailable (not set up / limit used up) or ClaudeError."""
    import anthropic

    reason = feature_reason(db, feature)
    if reason:
        raise ClaudeUnavailable(reason)
    model_id = params.pop("model", None) or model(db, feature)
    config = dict(params.pop("output_config", None) or {})
    chosen_effort = effort(db, feature, config.get("effort"))
    if chosen_effort:
        config["effort"] = chosen_effort
    if config:
        params["output_config"] = config
    messages = list(params.pop("messages"))
    total = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "searches": 0, "fetches": 0}
    served_by = model_id
    client = _client()
    response = None
    container = None
    try:
        for _ in range(max_resumes + 1):
            kw = dict(params, model=model_id, messages=messages)
            if container:
                kw["container"] = container
            if model_id in NO_FALLBACK:
                response = client.beta.messages.create(**kw)
            else:  # a refusal is re-run on a fallback model inside the same call
                response = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
            _add_usage(total, response)
            served_by = getattr(response, "model", None) or served_by
            c = getattr(response, "container", None)
            if c is not None and getattr(c, "id", None):
                container = c.id
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
    except anthropic.AnthropicError as e:
        _record(db, feature, served_by, total, article_id, ok=False, note=_friendly(e))
        log.warning("Claude %s failed: %s", feature, e)
        raise ClaudeError(_friendly(e)) from e
    if response.stop_reason == "pause_turn":
        _record(db, feature, served_by, total, article_id, ok=False, note="Still working after several rounds")
        raise ClaudeError("Claude was still working after several rounds and was stopped. Try again.")
    if response.stop_reason == "refusal":
        _record(db, feature, served_by, total, article_id, ok=False, note="Declined")
        raise ClaudeError("Claude declined this request. Try different wording or pictures.")
    cost = _record(db, feature, served_by, total, article_id, ok=True,
                   note="Cut short (answer too long)" if response.stop_reason == "max_tokens" else None)
    return response, cost, total


def text_of(response) -> str:
    return "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text").strip()


def _json_of(response) -> dict:
    import json

    text = text_of(response)
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ClaudeError("Claude's answer couldn't be read. Try again.") from e
    if not isinstance(data, dict):
        raise ClaudeError("Claude's answer couldn't be read. Try again.")
    return data


def test_call(db: Session) -> dict:
    """Settings > Claude > Test: a one-line answer, to show the key works (about $0.001)."""
    r, cost, _ = create(db, "test", max_tokens=300, output_config={"effort": "low"},
                     messages=[{"role": "user", "content": "Reply with exactly: Claude is connected."}])
    return {"answer": text_of(r) or "(no answer)", "cost": round(cost, 4), "model": getattr(r, "model", "")}


# --- notes added to a draft as sources ----------------------------------------------------------------------------


def is_note(url: str | None) -> bool:
    return (url or "").startswith(NOTE_URL + "/")


def _note_source(db: Session) -> Source:
    src = db.scalar(select(Source).where(Source.url == NOTE_URL))
    if src is None:
        src = Source(name=NOTE_SOURCE_NAME, type="manual", url=NOTE_URL, active=False, category="Business")
        db.add(src)
        db.flush()
    return src


def attach_note(db: Session, article: GeneratedArticle, kind: str, title: str, text: str) -> RawArticle:
    """Add Claude's notes to the draft's sources (replacing an earlier note of the same kind): Rewrite works them
    in, and the fact check knows them. The draft's text isn't changed: the editor may have edited it."""
    for old in [s for s in article.sources if is_note(s.url) and s.url.startswith(f"{NOTE_URL}/{kind}/")]:
        article.sources.remove(old)
        db.delete(old)
    raw = RawArticle(
        source_id=_note_source(db).id, url=f"{NOTE_URL}/{kind}/{article.id}/{time.time_ns()}", title=title[:800],
        text=text, status="extracted", published_at=datetime.now(timezone.utc),
    )
    db.add(raw)
    db.flush()
    article.sources.append(raw)
    return raw


# --- web research -----------------------------------------------------------------------------------------------------

RESEARCH_SYSTEM = """You are a research assistant for the editors of Potomac24, a regional news site for
entrepreneurs, startups, innovation and the economy in Maryland, Virginia, Pennsylvania and Washington, D.C. You
research ONE story so an editor can write a complete, accurate article about it.

Use web search and web fetch. Look for, in this order:
1. The same news elsewhere: the organization's own announcement or page about it, and other reports of it. Note
   every extra fact: amounts, dates, deadlines, places, names with titles, who is eligible, quotes.
2. Background on the organization, program, agency or company in the story, from its own website or reliable
   coverage: what it is, who runs or funds it, when it started, what it does, other programs or results.
3. What happens next: deadlines, events, how to apply or take part, with the links.

Rules:
- Report only what the pages say. Never guess or fill gaps from memory. What you can't find goes under NOT FOUND.
- One fact per bullet line, each ending with its source page in square brackets: [https://...].
- Keep names, titles, numbers and dates exactly as the page gives them. Say so when sources disagree.
- Skip other stories, and people or companies with similar names. A page that only repeats the story's own source
  adds nothing.
- Never identify people from photos. Leave out private contact details.
- Plain text. Use exactly these headings: SAME NEWS ELSEWHERE, ABOUT THE ORGANIZATION OR PROGRAM, WHAT HAPPENS NEXT,
  NOT FOUND."""

RESEARCH_TOOLS = [
    {"type": "web_search_20250305", "name": "web_search", "max_uses": 4,
     "user_location": {"type": "approximate", "region": "Maryland", "country": "US", "timezone": "America/New_York"}},
    {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 4, "max_content_tokens": 6000,
     "citations": {"enabled": True}},
]

_URL = re.compile(r"https?://[^\s\]\)>\"']+")


def _story_brief(db: Session, article: GeneratedArticle) -> str:
    from app.models import DeskItem

    desk = db.scalar(select(DeskItem).where(DeskItem.article_id == article.id).limit(1))
    dates = [s.published_at for s in article.sources if s.published_at and not is_note(s.url)]
    when = min(dates).astimezone(ET).strftime("%b %d, %Y") if dates else "unknown"
    sources = [f"- {s.title or ''} {s.url}".strip() for s in article.sources if s.url.startswith("http")][:8]
    body = re.sub(r"\s+", " ", article.body_text)[:1800]
    return "\n".join(filter(None, [
        f"HEADLINE: {article.headline}",
        f"SUBHEADLINE: {article.dek}" if article.dek else None,
        f"ORGANIZATION: {desk.org_name}" if desk is not None and desk.org_name else None,
        f"NEWS DATE: {when}",
        f"WHAT THE DRAFT SAYS NOW: {body}",
        "SOURCES WE ALREADY HAVE (you may open them):\n" + "\n".join(sources) if sources else None,
        "Search at most 4 times and open at most 4 pages. Research this story.",
    ]))


def _pages(response) -> list[dict]:
    """The pages Claude's notes rest on: cited search results and pages it opened, in order, once each."""
    seen: dict[str, str] = {}
    for b in response.content:
        t = getattr(b, "type", "")
        if t == "text":
            for c in getattr(b, "citations", None) or []:
                url = getattr(c, "url", None)
                if url and url not in seen:
                    seen[url] = getattr(c, "title", None) or ""
        elif t == "web_fetch_tool_result":
            content = getattr(b, "content", None)
            url = getattr(content, "url", None)
            if url and url not in seen:
                doc = getattr(content, "content", None)
                seen[url] = getattr(doc, "title", None) or ""
    for url in _URL.findall(text_of(response)):
        url = url.rstrip(".,;")
        seen.setdefault(url, "")
    return [{"url": u, "title": t} for u, t in seen.items() if not is_note(u)][:30]


def research(db: Session, article: GeneratedArticle) -> dict:
    """Claude searches the web for the story and reads the pages it finds; its notes (each fact with its page)
    join the draft's sources. Saved as fact_check.claude_research."""
    r, cost, usage = create(db, "research", article_id=article.id, max_tokens=8000, system=RESEARCH_SYSTEM,
                     tools=RESEARCH_TOOLS, output_config={"effort": "medium"},
                     messages=[{"role": "user", "content": _story_brief(db, article)}])
    notes = text_of(r)
    if not notes:
        raise ClaudeError("Claude found nothing to report for this story. Try again later.")
    pages = _pages(r)
    raw = attach_note(db, article, "research", f"Web research notes: {article.headline}",
                      f"WEB RESEARCH NOTES (each fact ends with the page it comes from)\n\n{notes}")
    found = len(re.findall(r"^\s*[-•*]\s", notes, flags=re.M))
    result = {
        "at": datetime.now(timezone.utc).isoformat(),
        "model": getattr(r, "model", ""),
        "notes": notes[:12000],
        "pages": pages,
        "facts": found,
        "searches": usage["searches"],
        "pages_opened": usage["fetches"],
        "cost": round(cost, 4),
        "source_id": raw.id,
    }
    article.fact_check = {**(article.fact_check or {}), "claude_research": result}
    db.commit()
    return result


# --- pictures ---------------------------------------------------------------------------------------------------------

# Picture candidates Claude may look at: real photos and the editors' own uploads, not the news card, designed
# cards, AI pictures or stock photos (which show nothing of the story).
# Public figures' portraits and organization logos have nothing to read either.
_NOT_STORY_PICTURES = {"card", "design", "ai_generated", "ai_edit", "text", "company", "congress"}


def story_pictures(article: GeneratedArticle, limit: int = MAX_PICTURES) -> list[str]:
    urls: list[str] = []
    for c in article.image_candidates or []:
        if (c.get("stock") or c.get("ai_generated") or c.get("person") or c.get("text_added")
                or c.get("provider") in _NOT_STORY_PICTURES):
            continue
        if c.get("url"):
            urls.append(c["url"])
    urls += [s.image_url for s in article.sources if s.image_url]
    return list(dict.fromkeys(urls))[:limit]


def _prepared(data: bytes) -> tuple[str, str] | None:
    """(base64, media type) for Claude: at most PICTURE_EDGE pixels a side, as JPEG (PNG when transparent)."""
    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        return None
    img.thumbnail((PICTURE_EDGE, PICTURE_EDGE))
    buf = io.BytesIO()
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img.save(buf, "PNG", optimize=True)
        media = "image/png"
    else:
        img.convert("RGB").save(buf, "JPEG", quality=85)
        media = "image/jpeg"
    return base64.standard_b64encode(buf.getvalue()).decode("ascii"), media


def _image_block(data: bytes) -> dict | None:
    prepared = _prepared(data)
    if prepared is None:
        return None
    b64, media = prepared
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}}


def _load_pictures(db: Session, urls: list[str]) -> tuple[list[tuple[str, dict]], list[dict]]:
    from app.services import daily_desk, image_edit

    got, failed = [], []
    for url in urls:
        try:
            block = _image_block(daily_desk.photo_bytes(db, url))
        except image_edit.ImageEditError as e:
            failed.append({"url": url, "why": str(e)[:200]})
            continue
        if block is None:
            failed.append({"url": url, "why": "Not a picture the AI can open."})
        else:
            got.append((url, block))
    return got, failed


READ_PICTURES_SYSTEM = """You help the editors of Potomac24, a regional news site. You get the pictures of ONE news
story (photos, event flyers, posters, slides, screenshots of posts) and its headline. For each picture:
- text: ALL the text in it, exactly as written (titles, names, job titles, organizations, dates, times, places,
  prices, links), one item per line, in reading order. "" when it has none.
- shows: one plain sentence on what it shows ("a panel of four people on a stage under a TEDCO banner"), usable as
  the picture's alt text.
- facts: the details a news story could use, as short statements ("The workshop is on Jan 14 at 6 p.m.", "Tickets
  cost $25"). Only what the picture itself states. [] when there are none.
Never say who a person is from their face: name someone only when a caption or badge in the picture says so."""

READ_PICTURES_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {"pictures": {"type": "array", "items": {
            "type": "object",
            "properties": {"number": {"type": "integer"}, "text": {"type": "string"}, "shows": {"type": "string"},
                           "facts": {"type": "array", "items": {"type": "string"}}},
            "required": ["number", "text", "shows", "facts"], "additionalProperties": False}}},
        "required": ["pictures"], "additionalProperties": False,
    },
}


def read_pictures(db: Session, article: GeneratedArticle) -> dict:
    """Claude reads the story's pictures (up to four): their text and the facts they state join the draft's sources,
    and what each shows becomes its alt text. Saved as fact_check.picture_reading."""
    urls = story_pictures(article)
    if not urls:
        raise ClaudeError("This draft has no photos or flyers to read (the news card and AI pictures don't count). "
                          "Add a photo first, or use Find more pictures.")
    got, failed = _load_pictures(db, urls)
    if not got:
        raise ClaudeError("None of the draft's pictures could be opened: " + "; ".join(f["why"] for f in failed[:2]))
    content: list[dict] = []
    for i, (_, block) in enumerate(got, 1):
        content += [{"type": "text", "text": f"PICTURE {i}:"}, block]
    content.append({"type": "text", "text": f"STORY HEADLINE: {article.headline}\nRead the {len(got)} picture(s)."})
    r, cost, _ = create(db, "read_pictures", article_id=article.id, max_tokens=6000, system=READ_PICTURES_SYSTEM,
                     output_config={"effort": "medium", "format": READ_PICTURES_FORMAT},
                     messages=[{"role": "user", "content": content}])
    answers = {p.get("number"): p for p in _json_of(r).get("pictures") or [] if isinstance(p, dict)}
    pictures = []
    for i, (url, _) in enumerate(got, 1):
        p = answers.get(i) or {}
        pictures.append({"url": url, "text": str(p.get("text") or "").strip(), "shows": str(p.get("shows") or "").strip(),
                         "facts": [str(f).strip() for f in p.get("facts") or [] if str(f).strip()]})
    # What each picture shows is its alt text (an editor's own wording stays).
    shows = {p["url"]: p["shows"] for p in pictures if p["shows"]}
    article.image_candidates = [{**c, "alt": shows[c["url"]]} if c.get("url") in shows and not c.get("alt") else c
                                for c in article.image_candidates or []]
    useful = [p for p in pictures if p["text"] or p["facts"]]
    source_id = None
    if useful:
        parts = []
        for n, p in enumerate(useful, 1):
            facts = "\n".join(f"- {f}" for f in p["facts"])
            parts.append("\n".join(filter(None, [f"PICTURE {n}: {p['shows']}", f"Text in it:\n{p['text']}" if p["text"] else None,
                                                 f"Facts it states:\n{facts}" if facts else None])))
        raw = attach_note(db, article, "pictures", f"Text in the story's pictures: {article.headline}",
                          "TEXT AND DETAILS IN THE STORY'S PICTURES\n\n" + "\n\n".join(parts))
        source_id = raw.id
    result = {"at": datetime.now(timezone.utc).isoformat(), "model": getattr(r, "model", ""), "pictures": pictures,
              "not_read": failed, "cost": round(cost, 4), "source_id": source_id}
    article.fact_check = {**(article.fact_check or {}), "picture_reading": result}
    db.commit()
    return result


PICTURE_RULES = """House style for AI pictures on Potomac24 (an illustration, never passed off as a news photo):
- A clean, modern editorial illustration of the story's setting, objects or idea, true to the region (Maryland,
  Virginia, Pennsylvania, Washington, D.C.) when the story says where.
- No real person's likeness and no recognizable faces: people only small, from behind, in silhouette, or as hands.
- No logos, brand marks, organization, product or website names, and no written words, signs, numbers or captions
  anywhere (any lettering is added separately).
- No flags or symbols that would suggest an endorsement, nothing gory, nothing misleading about what happened."""

PROMPT_FORMAT = {
    "type": "json_schema",
    "schema": {"type": "object",
               "properties": {"description": {"type": "string"}, "why": {"type": "string"}},
               "required": ["description", "why"], "additionalProperties": False},
}

CHECK_FORMAT = {
    "type": "json_schema",
    "schema": {"type": "object",
               "properties": {"ok": {"type": "boolean"}, "problems": {"type": "array", "items": {"type": "string"}},
                              "better_description": {"type": "string"}},
               "required": ["ok", "problems", "better_description"], "additionalProperties": False},
}


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def picture_prompt(db: Session, article: GeneratedArticle) -> dict:
    """Claude reads the story and looks at its real photos, then writes the description for a new AI picture
    (house style, no likeness, no logos or words). The editor can change it before the picture is made."""
    got, _ = _load_pictures(db, story_pictures(article, limit=3))
    content: list[dict] = []
    for i, (_, block) in enumerate(got, 1):
        content += [{"type": "text", "text": f"REAL PHOTO {i} from the story (for setting and mood only):"}, block]
    content.append({"type": "text", "text": "\n".join(filter(None, [
        f"HEADLINE: {article.headline}",
        f"SUBHEADLINE: {article.dek}" if article.dek else None,
        f"SUMMARY: {article.summary}" if article.summary else None,
        f"STORY: {_clip(article.body_text, 1500)}",
        "Write the description for ONE new AI picture for this story: setting, objects, composition, light, colours and "
        "mood, in 60-90 words, at most 550 characters. Follow the house style exactly. Don't copy a real photo, don't "
        "name the organization. In why, say in one sentence what the picture shows and why it fits.",
    ]))})
    r, cost, _ = create(db, "picture_prompt", article_id=article.id, max_tokens=2000, system=PICTURE_RULES,
                     output_config={"effort": "medium", "format": PROMPT_FORMAT},
                     messages=[{"role": "user", "content": content}])
    data = _json_of(r)
    description = _clip(str(data.get("description") or ""), 600)
    if len(description) < 3:
        raise ClaudeError("Claude didn't write a description. Try again.")
    return {"description": description, "why": str(data.get("why") or "").strip()[:400], "cost": round(cost, 4),
            "photos_seen": len(got)}


def check_picture(db: Session, data: bytes, description: str, text: str | None, article_id: int | None) -> dict:
    """Claude looks at a new AI picture: does it follow the description and the house style (no likeness, logos,
    stray or misspelled words, broken hands or faces)? A better description comes with problems, for one redraw."""
    block = _image_block(data)
    if block is None:
        raise ClaudeError("The new picture couldn't be opened for checking.")
    lettering = (f'The picture SHOULD show exactly this text, spelled exactly: "{text}". Any other text is a problem.'
                 if text else "The picture should have NO text at all.")
    r, cost, _ = create(db, "picture_check", article_id=article_id, max_tokens=2000, system=PICTURE_RULES,
                     output_config={"effort": "medium", "format": CHECK_FORMAT},
                     messages=[{"role": "user", "content": [block, {"type": "text", "text": (
                         f"This AI picture was made from this description:\n{description}\n\n{lettering}\n\n"
                         "Check it against the description and the house style. Problems to look for: a face that looks "
                         "like a real, recognizable person; logos or brand marks; text that shouldn't be there or is "
                         "misspelled; broken hands, faces or objects; a watermark; anything that doesn't match the "
                         "description. ok is true only when there is no real problem. problems: short plain sentences. "
                         "better_description: when not ok, the description rewritten to avoid the problems (same house "
                         "style, at most 550 characters); \"\" when ok.")}]}])
    out = _json_of(r)
    problems = [str(p).strip() for p in out.get("problems") or [] if str(p).strip()][:6]
    ok = bool(out.get("ok")) and not problems
    return {"ok": ok, "problems": problems, "better_description": _clip(str(out.get("better_description") or ""), 600),
            "cost": round(cost, 4)}


# --- the free AI's jobs on Claude (llm/router), per switch --------------------------------------------------------

_cache: dict[str, tuple[float, object]] = {}
CACHE_SECONDS = 30  # the router asks before every AI call: the switches are read from the database at most this often

JSON_RULE = ("\n\nAnswer with ONE JSON object only, exactly in the shape asked for: no markdown fences, no words "
             "before or after it.")


def _session() -> Session:
    from app.db import SessionLocal

    return SessionLocal()


def task_wants_claude(task: str) -> bool:
    """Should this router job try Claude first? (set up, and its switch on; read at most every CACHE_SECONDS)"""
    switch = TASK_SWITCH.get(task)
    if switch is None or _free_only.get() or not configured():
        return False
    hit = _cache.get("switches")
    if hit is None or time.monotonic() - hit[0] > CACHE_SECONDS:
        try:
            with _session() as db:
                hit = (time.monotonic(), switches(db))
        except Exception as e:  # noqa: BLE001 - never stop the free AI because the switches can't be read
            log.warning("Claude switches unreadable, using the free AI: %s", e)
            return False
        _cache["switches"] = hit
    return bool(hit[1].get(switch))


def complete_task(task: str, system: str, user: str, *, tier: str, json_mode: bool) -> tuple[str, str]:
    """One router job on Claude: (answer text, "claude:<model>"). Recorded like every Claude call. Raises
    ClaudeUnavailable (switched off, not set up, limit used up) or ClaudeError; the router then uses the free AI."""
    switch = TASK_SWITCH.get(task)
    if switch is None:
        raise ClaudeUnavailable(f"No Claude switch for the job '{task}'.")
    with _session() as db:
        r, _, _ = create(db, switch, max_tokens=16000, system=system + (JSON_RULE if json_mode else ""),
                         output_config={"effort": "low" if tier == "fast" else "medium"},
                         messages=[{"role": "user", "content": user}])
    text = text_of(r)
    if not text:
        raise ClaudeError("Claude gave an empty answer.")
    if r.stop_reason == "max_tokens":
        raise ClaudeError("Claude's answer was cut short (too long).")
    return text, f"claude:{getattr(r, 'model', '') or 'claude'}"


def read_file(data: bytes, mime: str, system: str, *, document: bool = False) -> tuple[str, str]:
    """A picture or scanned PDF attached in a Workspace, read by Claude (the "workspace" switch). (text, model)."""
    with _session() as db:
        reason = feature_reason(db, "workspace")
        if reason:
            raise ClaudeUnavailable(reason)
        if document:
            block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                    "data": base64.standard_b64encode(data).decode("ascii")}}
        else:
            block = _image_block(data)
            if block is None:
                raise ClaudeError("Not a picture Claude can open.")
        r, _, _ = create(db, "workspace", max_tokens=16000, system=system, output_config={"effort": "low"},
                         messages=[{"role": "user", "content": [block, {"type": "text", "text": "Read this file."}]}])
    text = text_of(r)
    if not text:
        raise ClaudeError("Claude found no text in this file.")
    return text, f"claude:{getattr(r, 'model', '') or 'claude'}"
