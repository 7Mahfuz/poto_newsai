"""One interface for all LLM calls, with per-task provider order, free-tier pacing and fallback.

    router.complete_json("writer", system, user)  -> (dict, "gemini:gemini-3.8-flash")

Each task lists providers in preference order. If a provider is not configured, is rate-limited
(429) or errors, the next one is tried. Calls are paced with a simple per-provider rate limiter
so the free tiers are not exhausted by bursts.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol

from app.services import provider_prefs

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class RateLimited(LLMError):
    pass


class Provider(Protocol):
    name: str

    def available(self) -> bool: ...

    def complete(self, system: str, user: str, *, model_tier: str, json_mode: bool, temperature: float) -> str: ...


def call_with_keys(pool, call, is_rate_limit):
    """Run `call(slot)` on the pool's next free key. On a 429 the key is benched and the next
    key is tried at once; when every key is benched, raise RateLimited for provider fallback."""
    from app.services.llm.keypool import AllKeysLimited

    tried: set[int] = set()
    while True:
        try:
            slot = pool.acquire(exclude=tried)
        except AllKeysLimited as e:
            raise RateLimited(str(e)) from e
        try:
            return call(slot)
        except Exception as e:  # noqa: BLE001
            if not is_rate_limit(e):
                raise
            log.info("%s rate-limited or refused, rotating to next key: %s", slot.label, str(e)[:160])
            pool.cooldown(slot, str(e), getattr(e, "rest_seconds", None))
            tried.add(slot.index)


class RateLimiter:
    """Sliding-window limiter: at most `rpm` calls in any 60-second window."""

    def __init__(self, rpm: int):
        self.rpm = max(1, rpm)
        self.calls: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] > 60:
                    self.calls.popleft()
                if len(self.calls) < self.rpm:
                    self.calls.append(now)
                    return
                sleep_for = 60 - (now - self.calls[0]) + 0.05
            time.sleep(max(0.05, sleep_for))


@dataclass
class Route:
    providers: list[str]  # preference order: "gemini" / "groq" / "freemodel" / "bynara" / "tokenharbor" / "openrouter" / "gemini_web"
    model_tier: str  # "fast" | "smart"
    temperature: float = 0.3


# The official APIs go first: Groq is very fast for per-article extraction and Gemini's long context suits
# multi-source writing. Then the free gateways FreeModel (1M tokens a month), NaraRouter (daily free allowance on its
# "-free" models), TokenHarbor (weekly free allowance on ":free" models) and OpenRouter (50 free requests a day), added 2026-12-12. Our own Gemini web API (GEMINI_WEB_URL) is the last resort (owner's choice, 2026-12-11):
# it is often slow (a call can wait up to GEMINI_WEB_TIMEOUT, 180 s), which held up every task while it was first.
ROUTES: dict[str, Route] = {
    "facts": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.1),
    "writer": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.6),
    "rewrite": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.8),
    "factcheck": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.0),
    "image_keywords": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.5),
    "headlines": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.8),
    "polish": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.4),
    "transcript_polish": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.2),
    "transcript_revise": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.4),
    "opportunity_extract": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.1),
    "event_extract": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.1),
    "event_filter": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.0),
    "cover_design": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.5),
    # Editorial workspace: long material, so Gemini's long context goes before Groq.
    "workspace_chat": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.4),
    "workspace_extract": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.1),
    # Social pack, Scoop Radar answers, Ecosystem Map and the Live Event Desk.
    "social_pack": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.6),
    "graph_extract": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.0),
    "ecosystem_ask": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.2),
    # Live moments must come back fast while the event is still going: Groq first.
    "live_moments": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.1),
    # Daily desk: file each automatic draft under potomac24.com categories and describe its AI picture.
    "desk_tags": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.2),
    # Social posts: is this page the same story as the post? (a double check before both become one draft)
    "same_story": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.0),
    # Maryland MedTech: is this post or page news, or a greeting? (before anything is written)
    "news_check": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.0),
    # General News: does an item fit the client's brief, and the Regional brief (summaries, why it matters, leads).
    "general_check": Route(["groq", "gemini", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "fast", 0.0),
    "general_brief": Route(["gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter", "gemini_web"], "smart", 0.2),
}


LABEL = {
    "gemini": "Gemini", "groq": "Groq", "freemodel": "FreeModel", "bynara": "NaraRouter free models",
    "tokenharbor": "TokenHarbor free models", "openrouter": "OpenRouter free models", "gemini_web": "Gemini web API",
}

# What an editor can order in Settings: every "smart" task (writing, rewriting, review ...) shares one order and every
# "fast" task (reading each article, screening) another. The built-in order of each is that of one typical task.
TIERS: dict[str, dict] = {
    "smart": {"title": "Writing, rewriting & review", "default_task": "writer",
              "description": "Writes the story, rewrites it, checks facts, suggests headlines, quick edits, transcripts, the social pack."},
    "fast": {"title": "Reading articles", "default_task": "facts",
             "description": "Pulls the facts out of each source article, screens events, files the drafts under categories, checks same-story."},
}


def default_order(tier: str) -> list[str]:
    return list(ROUTES[TIERS[tier]["default_task"]].providers)


def tier_choice(tier: str, prefs: dict | None = None) -> tuple[list[str], list[str]]:
    """(the order, the providers switched off) for a tier: the saved choice, else the built-in order. A provider added
    to the code later is appended, so a saved order never hides it."""
    saved = (prefs if prefs is not None else provider_prefs.get("ai")).get(tier) or {}
    base = default_order(tier)
    order = [p for p in dict.fromkeys(saved.get("order") or []) if p in base]
    order += [p for p in base if p not in order]
    off = [p for p in dict.fromkeys(saved.get("off") or []) if p in base]
    return order, off


def route_providers(route: Route) -> list[str]:
    """The providers to try for a route: the editor's order for its tier (switched-off ones left out), else the route's own."""
    prefs = provider_prefs.get("ai")
    if not prefs.get(route.model_tier):
        return route.providers
    order, off = tier_choice(route.model_tier, prefs)
    return [p for p in order if p not in off]


_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json(text: str) -> dict:
    cleaned = _JSON_FENCE.sub("", text.strip())
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):  # e.g. a bare list: callers expect an object (ValueError -> retried)
        raise ValueError(f"expected a JSON object, got {type(data).__name__}")
    return data


class LLMRouter:
    def __init__(self, providers: dict[str, Provider], limiters: dict[str, RateLimiter], max_attempts: int = 3):
        self.providers = providers
        self.limiters = limiters
        self.max_attempts = max_attempts

    def complete_json(self, task: str, system: str, user: str) -> tuple[dict, str]:
        return self._complete(task, system, user, json_mode=True)

    def complete_text(self, task: str, system: str, user: str) -> tuple[str, str]:
        """A free-text answer (markdown), for chat. Same provider order, pacing and fallback as JSON calls."""
        return self._complete(task, system, user, json_mode=False)

    def _complete(self, task: str, system: str, user: str, *, json_mode: bool):
        route = ROUTES[task]
        errors: list[str] = []
        answer = self._try_claude(task, route, system, user, json_mode, errors)
        if answer is not None:
            return answer
        for pname in route_providers(route):
            provider = self.providers.get(pname)
            if provider is None or not provider.available():
                errors.append(f"{pname}: not configured")
                continue
            for attempt in range(self.max_attempts):
                limiter = self.limiters.get(pname)
                if limiter:
                    limiter.wait()
                try:
                    raw = provider.complete(
                        system, user, model_tier=route.model_tier, json_mode=json_mode, temperature=route.temperature
                    )
                    model = f"{pname}:{getattr(provider, 'last_model', route.model_tier)}"
                    if json_mode:
                        return parse_json(raw), model
                    text = (raw or "").strip()
                    if not text:
                        raise ValueError("empty answer")
                    return text, model
                except RateLimited as e:
                    errors.append(f"{pname}: rate limited ({e})")
                    pool = getattr(provider, "pool", None)
                    if pool is not None and pool.all_resting():
                        break  # every key is benched for a while: waiting seconds won't help, fall back now
                    if attempt < self.max_attempts - 1:
                        time.sleep(min(30, 4 * (2**attempt)))
                        continue
                    break  # give the next provider a go
                except (json.JSONDecodeError, ValueError) as e:
                    errors.append(f"{pname}: bad {'JSON' if json_mode else 'answer'} ({e})")
                    continue  # retry same provider once more
                except Exception as e:  # noqa: BLE001 - provider SDK errors vary
                    errors.append(f"{pname}: {type(e).__name__}: {e}")
                    break
        # Callers tell "nothing set up" from "everything failed" by the words "not configured", so those notes
        # are only listed when no provider is set up at all; otherwise they would hide the real failures.
        tried = [e for e in errors if not e.endswith(": not configured")]
        raise LLMError(f"All providers failed for task '{task}': " + " | ".join(tried[-6:] if tried else errors))

    @staticmethod
    def _try_claude(task: str, route: Route, system: str, user: str, json_mode: bool, errors: list[str]):
        """Claude first, when this job's switch is on in Settings > Claude (paid). Any problem (switched off, monthly
        limit used up, an error, an answer that isn't JSON) falls back to the free providers below."""
        from app.services import claude

        if not claude.task_wants_claude(task):
            return None
        try:
            raw, model = claude.complete_task(task, system, user, tier=route.model_tier, json_mode=json_mode)
        except claude.ClaudeUnavailable:
            return None
        except claude.ClaudeError as e:
            log.info("Claude failed for %s, using the free AI: %s", task, e)
            errors.append(f"claude: {e}")
            return None
        if not json_mode:
            return raw.strip(), model
        try:
            return parse_json(raw), model
        except (json.JSONDecodeError, ValueError) as e:
            errors.append(f"claude: bad JSON ({e})")
            return None


_router: LLMRouter | None = None
_router_lock = threading.Lock()


def get_router() -> LLMRouter:
    global _router
    with _router_lock:
        if _router is None:
            from app.services.llm.gemini import GeminiProvider
            from app.services.llm.gemini_web import GeminiWebProvider
            from app.services.llm.groq_provider import GroqProvider
            from app.services.llm.openai_compat import (
                BynaraProvider,
                FreeModelProvider,
                OpenRouterProvider,
                TokenHarborProvider,
            )

            # Pacing is per key inside each provider's KeyPool, so no provider-wide limiter here.
            _router = LLMRouter(
                providers={
                    "gemini_web": GeminiWebProvider(),
                    "gemini": GeminiProvider(),
                    "groq": GroqProvider(),
                    "freemodel": FreeModelProvider(),
                    "bynara": BynaraProvider(),
                    "tokenharbor": TokenHarborProvider(),
                    "openrouter": OpenRouterProvider(),
                },
                limiters={},
            )
        return _router


def key_status() -> dict[str, list[dict]]:
    """Per-key usage for the Settings page (never includes the keys themselves)."""
    return {name: p.pool.status() for name, p in get_router().providers.items() if hasattr(p, "pool")}
