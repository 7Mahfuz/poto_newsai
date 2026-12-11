"""Test chat (/letschat): talk to any configured AI provider, and to any one of its keys, directly.

Nothing is saved: the page sends the whole conversation each time. "auto" tries every provider and
key in turn until one answers, and reports what failed on the way, so a dead or rate-limited key
shows up at once. Keys are never returned, only their label and last four characters.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.services.llm.router import get_router

ORDER = ("gemini", "groq", "cloudflare", "gemini_web")  # own Gemini web API last: often slow
LABELS = {
    "gemini_web": "Gemini web API (own server)",
    "gemini": "Google Gemini",
    "groq": "Groq",
    "cloudflare": "Cloudflare Workers AI",
}
CF_CHAT_MODELS = [
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "@cf/meta/llama-3.1-8b-instruct-fast",
    "@cf/mistralai/mistral-small-3.1-24b-instruct",
    "@cf/qwen/qwq-32b",
]
CF_RUN_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
DEFAULT_SYSTEM = "You are a helpful assistant. Answer clearly; use markdown when it helps."


# --- live model lists ------------------------------------------------------------------------------

_MODEL_CACHE: dict[str, tuple[float, list[dict]]] = {}
_MODEL_TTL = 600  # seconds
# Models in a provider's list that are not for text chat (speech, pictures, music, safety filters...).
# They are still shown, in their own group, so anything can be tried.
_SPECIAL = (
    "whisper", "orpheus", "prompt-guard", "llama-guard", "safeguard", "-lora", "phonellm",
    "image", "banana", "tts", "lyria", "transcribe", "embedding", "aqa", "robotics", "computer-use",
    "deep-research", "customtools", "native-audio",
)  # fmt: skip
# Cloudflare models its catalogue no longer lists but that still answer (checked 2026-12-11).
# Deprecated ones answer HTTP 410 and are left out.
CF_UNLISTED = [
    "@cf/meta/llama-3.1-8b-instruct",
    "@cf/meta/llama-3.1-8b-instruct-fast",
    "@cf/meta/llama-3.1-70b-instruct",
    "@cf/meta/llama-3.2-3b-instruct",
    "@cf/mistral/mistral-7b-instruct-v0.1",
    "@hf/mistral/mistral-7b-instruct-v0.2",
]
GROUP_ORDER = {"chat": 0, "unlisted": 1, "paid": 2, "special": 3}


def _group(model_id: str) -> str:
    return "special" if any(x in model_id for x in _SPECIAL) else "chat"


def _list_gemini_web(key: Key) -> list[dict]:
    s = get_settings()
    r = httpx.get(
        s.gemini_web_url.strip().rstrip("/") + "/models",
        headers={"Authorization": f"Bearer {key.secret}"},
        timeout=httpx.Timeout(60, connect=15),
    )
    if r.status_code != 200:
        raise RuntimeError(_err(r))
    out = []
    for m in r.json().get("data", []):
        label = " · ".join(x for x in (m.get("name"), m.get("use")) if x)
        if m.get("resting"):
            label += " (resting)"
        out.append({"id": m["id"], "label": f"{m['id']} — {label}" if label else m["id"], "group": "chat"})
    return out


def _list_gemini(key: Key) -> list[dict]:
    provider = get_router().providers["gemini"]
    client = provider._client(provider.pool.slots[key.index])  # v1beta: lists more than v1
    out = []
    for m in client.models.list():
        name = (m.name or "").removeprefix("models/")
        if "generateContent" not in (m.supported_actions or []):
            continue  # embeddings only
        label = name if not m.display_name or m.display_name.lower() == name else f"{name} — {m.display_name}"
        out.append({"id": name, "label": label, "group": _group(name)})
    return out


def _list_groq(key: Key) -> list[dict]:
    r = httpx.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key.secret}"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(_err(r))
    out = []
    for m in r.json().get("data", []):
        if m.get("active") is False:
            continue
        ctx = m.get("context_window")
        label = f"{m['id']} — {ctx // 1024}k context" if ctx and ctx >= 1024 else m["id"]
        out.append({"id": m["id"], "label": label, "group": _group(m["id"])})
    return out


def _list_cloudflare(key: Key) -> list[dict]:
    account, token = key.secret.split(":", 1)
    r = httpx.get(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search",
        params={"task": "Text Generation", "per_page": 200},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(_err(r))
    out = []
    for m in r.json().get("result", []):
        props = {p.get("property_id"): p.get("value") for p in m.get("properties") or []}
        paid = str(props.get("require_workers_paid")).lower() == "true"
        group = "paid" if paid else _group(m["name"])
        out.append({"id": m["name"], "label": m["name"], "group": group})
    listed = {m["id"] for m in out}
    out += [{"id": m, "label": m, "group": "unlisted"} for m in CF_UNLISTED if m not in listed]
    return out


LISTS = {"gemini_web": _list_gemini_web, "gemini": _list_gemini, "groq": _list_groq, "cloudflare": _list_cloudflare}


def list_models(provider: str, refresh: bool = False) -> dict:
    """Every model the provider lists, asked from the provider itself and merged over all its keys
    (accounts can differ), grouped chat / unlisted / paid / special. Cached 10 minutes."""
    cached = _MODEL_CACHE.get(provider)
    if cached and not refresh and time.monotonic() - cached[0] < _MODEL_TTL:
        return {"models": cached[1], "error": None}
    errors: list[str] = []
    merged: dict[str, dict] = {}
    for k in _keys(provider):
        try:
            models = LISTS[provider](k)
        except Exception as e:  # noqa: BLE001
            errors.append(f"Key #{k.index + 1}: {type(e).__name__}: {str(e)[:200]}")
            continue
        for m in models:
            m = merged.setdefault(m["id"], {**m, "keys": []})
            m["keys"].append(k.index)
    if not merged:
        fallback = [{"id": m, "label": m, "group": "chat", "keys": []} for m in _models(provider)[1]]
        return {"models": fallback, "error": " | ".join(errors) or "not configured"}
    models = sorted(merged.values(), key=lambda m: (GROUP_ORDER[m["group"]], m["id"]))
    _MODEL_CACHE[provider] = (time.monotonic(), models)
    return {"models": models, "error": None}


class ChatFailed(Exception):
    def __init__(self, message: str, attempts: list[dict]):
        super().__init__(message)
        self.attempts = attempts


@dataclass
class Key:
    index: int
    secret: str  # the key itself, or "account:token" for Cloudflare
    tail: str  # what the page shows


def _tail(s: str) -> str:
    s = s.strip()
    return f"…{s[-4:]}" if len(s) > 8 else "…"


def _keys(provider: str) -> list[Key]:
    s = get_settings()
    if provider == "cloudflare":
        return [Key(i, f"{a}:{t}", f"account {_tail(a)}") for i, (a, t) in enumerate(s.cloudflare_pairs)]
    p = get_router().providers.get(provider)
    if p is None or not hasattr(p, "pool"):
        return []
    return [Key(slot.index, slot.key, _tail(slot.key)) for slot in p.pool.slots]


def _models(provider: str) -> tuple[str, list[str]]:
    s = get_settings()
    if provider == "gemini_web":
        return s.gemini_web_model, [s.gemini_web_model]
    if provider == "gemini":
        return s.gemini_model, list(dict.fromkeys([s.gemini_model, "gemini-2.5-flash", "gemini-2.5-pro"]))
    if provider == "groq":
        return s.groq_model_smart, list(dict.fromkeys([s.groq_model_smart, s.groq_model_fast, "llama-3.3-70b-versatile"]))
    return CF_CHAT_MODELS[0], CF_CHAT_MODELS


def options() -> list[dict]:
    """Every provider, configured or not, with its keys (labels only) and suggested models."""
    pools = {name: getattr(p, "pool", None) for name, p in get_router().providers.items()}
    out = []
    for name in ORDER:
        keys = _keys(name)
        status = {}
        if pools.get(name) is not None:
            status = {i: st for i, st in enumerate(pools[name].status())}
        default_model, models = _models(name)
        out.append(
            {
                "id": name,
                "label": LABELS[name],
                "configured": bool(keys),
                "default_model": default_model,
                "models": models,
                "keys": [
                    {
                        "index": k.index,
                        "label": f"Key #{k.index + 1} · {k.tail}",
                        "calls": status.get(k.index, {}).get("calls"),
                        "resting_s": status.get(k.index, {}).get("cooling_down_s", 0),
                    }
                    for k in keys
                ],
            }
        )
    return out


# --- one call on one key -------------------------------------------------------------------------


def _err(r: httpx.Response) -> str:
    try:
        data = r.json()
        msg = data.get("error") or data.get("errors") or data
        if isinstance(msg, dict):
            msg = msg.get("message") or msg
        return f"HTTP {r.status_code}: {str(msg)[:300]}"
    except ValueError:
        return f"HTTP {r.status_code}: {r.text[:300]}"


def _openai_messages(system: str, messages: list[dict]) -> list[dict]:
    return [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in messages]


def _call_gemini_web(key: Key, model: str, system: str, messages: list[dict], temperature: float) -> tuple[str, str]:
    s = get_settings()
    url = s.gemini_web_url.strip().rstrip("/") + "/chat/completions"
    r = httpx.post(
        url,
        # fallback false: a model picked on purpose must answer itself, not hand over to another one.
        json={
            "model": model,
            "messages": _openai_messages(system, messages),
            "temperature": temperature,
            "fallback": model == s.gemini_web_model,
        },
        headers={"Authorization": f"Bearer {key.secret}"},
        timeout=httpx.Timeout(s.gemini_web_timeout, connect=15),
    )
    if r.status_code != 200:
        raise RuntimeError(_err(r))
    data = r.json()
    text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    return text, data.get("model") or model


def _call_gemini(key: Key, model: str, system: str, messages: list[dict], temperature: float) -> tuple[str, str]:
    from google.genai import types

    provider = get_router().providers["gemini"]
    client = provider._client(provider.pool.slots[key.index])  # cached client for this key
    contents = [
        types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
        for m in messages
    ]
    config = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    resp = client.models.generate_content(model=model, contents=contents, config=config)
    return resp.text or "", model


def _call_groq(key: Key, model: str, system: str, messages: list[dict], temperature: float) -> tuple[str, str]:
    provider = get_router().providers["groq"]
    client = provider._client(provider.pool.slots[key.index])
    resp = client.chat.completions.create(model=model, temperature=temperature, messages=_openai_messages(system, messages))
    return resp.choices[0].message.content or "", getattr(resp, "model", None) or model


def _call_cloudflare(key: Key, model: str, system: str, messages: list[dict], temperature: float) -> tuple[str, str]:
    account, token = key.secret.split(":", 1)
    r = httpx.post(
        CF_RUN_URL.format(account=account, model=model),
        json={"messages": _openai_messages(system, messages), "temperature": temperature, "max_tokens": 2048},
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(120, connect=15),
    )
    if r.status_code != 200:
        raise RuntimeError(_err(r))
    result = r.json().get("result") or {}
    text = result.get("response")
    if text is None and result.get("choices"):
        text = result["choices"][0].get("message", {}).get("content")
    if text is not None and not isinstance(text, str):
        import json

        text = json.dumps(text, indent=2)
    return text or "", model


CALLS = {"gemini_web": _call_gemini_web, "gemini": _call_gemini, "groq": _call_groq, "cloudflare": _call_cloudflare}


def _count_call(provider: str, index: int) -> None:
    """Show test calls in the key usage on Settings too."""
    pool = getattr(get_router().providers.get(provider), "pool", None)
    if pool is not None and 0 <= index < len(pool.slots):
        pool.slots[index].total_calls += 1


def chat(
    messages: list[dict],
    provider: str = "auto",
    key_index: int | None = None,
    model: str | None = None,
    system: str | None = None,
    temperature: float = 0.5,
) -> dict:
    """Answer the last user message. provider "auto" = every provider in turn; key_index None = every key in turn."""
    system = (system or "").strip() or DEFAULT_SYSTEM
    names = list(ORDER) if provider == "auto" else [provider]
    attempts: list[dict] = []
    for name in names:
        keys = _keys(name)
        if not keys:
            attempts.append({"provider": name, "key": None, "error": "not configured (no key in .env)"})
            continue
        if key_index is not None and provider != "auto":
            keys = [k for k in keys if k.index == key_index]
            if not keys:
                raise ChatFailed(f"{LABELS[name]} has no key #{key_index + 1}.", attempts)
        use_model = (model or "").strip() if provider != "auto" else ""
        use_model = use_model or _models(name)[0]
        for k in keys:
            label = f"Key #{k.index + 1} · {k.tail}"
            start = time.monotonic()
            try:
                text, used_model = CALLS[name](k, use_model, system, messages, temperature)
                _count_call(name, k.index)
                if not text.strip():
                    raise RuntimeError("empty answer")
            except Exception as e:  # noqa: BLE001 - every SDK raises its own errors; show them as they are
                attempts.append({"provider": name, "key": label, "error": f"{type(e).__name__}: {str(e)[:400]}"})
                continue
            return {
                "reply": text.strip(),
                "provider": name,
                "provider_label": LABELS[name],
                "key": label,
                "model": used_model,
                "requested_model": use_model,  # differs from "model" when the provider switched models
                "ms": round((time.monotonic() - start) * 1000),
                "attempts": attempts,
            }
    if provider != "auto" and len(attempts) == 1:
        raise ChatFailed(f"{LABELS[names[0]]} didn't answer — {attempts[0]['error']}", attempts)
    raise ChatFailed("No provider or key answered. See each attempt below.", attempts)
