"""Free OpenAI-style gateways used as fallbacks after Gemini and Groq: FreeModel, NaraRouter, TokenHarbor and
OpenRouter.

    FREEMODEL_API_KEYS=fm_live_...  BYNARA_API_KEYS=sk-nry-...  TOKENHARBOR_API_KEYS=thk_live_...  OPENROUTER_API_KEYS=sk-or-v1-...

Each provider has several keys (rotated by the key pool) and, per tier, a list of models tried in
order on the same key. Free models are often busy upstream, so a model-level failure (the model is
rate-limited upstream, gone, or refuses the request) moves on to the next model, while a key-level
one (daily or monthly quota used up, key refused, too many requests a minute) benches the key and
moves on to the next key. When every model and key has failed, the router moves to the next provider.

Free-tier limits (checked 2026-12-12): OpenRouter allows 50 free-model requests a day per account
(1,000 once $10 of credits were bought), about 20 a minute; keys of one account share that limit.
FreeModel allows 1M tokens a month and 30 requests a minute, and answers HTTP 402 when the month's
tokens are used up. NaraRouter (router.bynara.id) has a daily free allowance (reset 07:00 WIB) on its
"-free" models only, 50 requests a minute and 5 at a time; with no credit left it answers "Insufficient
credits" (402, or 429 typed rate_limited). TokenHarbor's ":free" models never charge the balance; they share a
free allowance over a rolling 7 days, 60 requests a minute per account; other models answer 402 without balance.
"""

from __future__ import annotations

import threading

import httpx

from app.config import get_settings
from app.services import provider_prefs
from app.services.llm.keypool import KeyPool
from app.services.llm.router import LLMError, call_with_keys

_NETWORK_REST = 300  # service down or too slow: try the key again in 5 minutes


# The gateways whose model lists an editor can order in Settings (saved in provider_prefs "models").
GATEWAYS = ("freemodel", "bynara", "tokenharbor", "openrouter")


def model_choice(provider: str, tier: str, defaults: list[str], prefs: dict | None = None) -> dict:
    """The editor's model list for one gateway and kind of task: {"order", "off", "added", "customized"}.

    Saved as provider_prefs "models" -> {tier: {provider: {"order": [...], "off": [...], "added": [...]}}}. The .env models
    are always in the list (a model added to .env later is appended); "added" are model names the editor typed in."""
    saved = ((prefs if prefs is not None else provider_prefs.get("models")).get(tier) or {}).get(provider) or {}
    added = [m for m in dict.fromkeys(saved.get("added") or []) if m not in defaults]
    known = [*defaults, *added]
    order = [m for m in dict.fromkeys(saved.get("order") or []) if m in known]
    order += [m for m in known if m not in order]
    off = [m for m in dict.fromkeys(saved.get("off") or []) if m in known]
    return {"order": order, "off": off, "added": added, "customized": bool(saved)}


class KeyUnavailable(Exception):
    """This key can't answer right now; `rest_seconds` (None = the key pool decides from the message)
    tells the key pool how long to bench it."""

    def __init__(self, message: str, rest_seconds: float | None):
        super().__init__(message)
        self.rest_seconds = rest_seconds


def _is_key_unavailable(e: Exception) -> bool:
    return isinstance(e, KeyUnavailable)


def _error(r: httpx.Response) -> tuple[str, dict]:
    """The error message and its metadata (OpenRouter puts the upstream provider's details there)."""
    try:
        err = r.json().get("error") or {}
    except ValueError:
        return r.text[:200], {}
    if not isinstance(err, dict):
        return str(err)[:200], {}
    meta = err.get("metadata") if isinstance(err.get("metadata"), dict) else {}
    message = str(err.get("message") or r.text)
    if meta.get("raw"):
        message = f"{message}: {meta['raw']}"
    return message[:300], meta


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        keys: list[str],
        rpm: int,
        models_fast: list[str],
        models_smart: list[str],
        timeout: float,
        headers: dict[str, str] | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.strip().rstrip("/")
        self.models = {"fast": models_fast, "smart": models_smart or models_fast}
        self.pool = KeyPool(keys if (models_fast or models_smart) else [], rpm)
        self.timeout = timeout
        self.headers = headers or {}
        self.last_model = (models_smart or models_fast or ["?"])[0]
        self._http = http
        self._lock = threading.Lock()

    def available(self) -> bool:
        return len(self.pool) > 0

    def _client(self) -> httpx.Client:
        with self._lock:
            if self._http is None:
                self._http = httpx.Client(timeout=httpx.Timeout(self.timeout, connect=15))
            return self._http

    def _post(self, key: str, body: dict) -> httpx.Response:
        try:
            return self._client().post(
                f"{self.base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {key}", **self.headers},
            )
        except httpx.ConnectTimeout as e:  # the service itself can't be reached
            raise KeyUnavailable(f"can't reach {self.name}: {type(e).__name__}", _NETWORK_REST) from e
        except httpx.TimeoutException:
            raise  # one model too slow (NaraRouter's busy free models can hang for minutes): try the next model
        except httpx.TransportError as e:  # can't connect at all
            raise KeyUnavailable(f"can't reach {self.name}: {type(e).__name__}", _NETWORK_REST) from e

    def default_models(self, tier: str) -> list[str]:
        """The models from .env for this kind of task ("fast" or "smart")."""
        return list(self.models.get(tier) or self.models["fast"])

    def models_for(self, tier: str) -> list[str]:
        """The models to try, in order: the editor's choice from Settings (switched-off ones left out), else .env's."""
        defaults = self.default_models(tier)
        if self.name not in GATEWAYS:
            return defaults
        choice = model_choice(self.name, tier, defaults)
        return [m for m in choice["order"] if m not in choice["off"]] or defaults

    def complete(self, system: str, user: str, *, model_tier: str, json_mode: bool, temperature: float) -> str:
        return self._complete(self.models_for(model_tier), system, user, json_mode=json_mode, temperature=temperature)

    def try_model(self, model: str, system: str, user: str) -> str:
        """Ask one model only (Settings' Test button): same keys and error handling as a real call."""
        return self._complete([model], system, user, json_mode=False, temperature=0.0)

    def _complete(self, models: list[str], system: str, user: str, *, json_mode: bool, temperature: float) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        def call(slot):
            failures: list[str] = []
            for model in models:
                body: dict = {"model": model, "messages": messages, "temperature": temperature}
                if json_mode:
                    body["response_format"] = {"type": "json_object"}
                try:
                    r = self._post(slot.key, body)
                except httpx.TimeoutException:
                    failures.append(f"{model}: no answer within {self.timeout:.0f} s")
                    continue
                if r.status_code == 200:
                    try:
                        data = r.json()
                    except ValueError:
                        failures.append(f"{model}: answer was not JSON")
                        continue
                    if data.get("error"):  # OpenRouter can answer 200 with an upstream error inside
                        failures.append(f"{model}: {str(data['error'])[:160]}")
                        continue
                    text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                    if not text.strip():
                        failures.append(f"{model}: empty answer")
                        continue
                    self.last_model = data.get("model") or model
                    return text
                message, meta = _error(r)
                # 403 can also be about one model ("Claude Sonnet 5.5 is a paid model"): then try the next model.
                if r.status_code == 401 or (r.status_code == 403 and "model" not in message.lower()):
                    raise KeyUnavailable(f"HTTP {r.status_code} key refused: {message}", 3600)
                if r.status_code == 402:  # out of credits / the month's free tokens: rests for 6 hours
                    raise KeyUnavailable(f"HTTP 402 out of credits: {message}", 6 * 3600)
                if r.status_code == 429 and "insufficient credits" in message.lower():
                    raise KeyUnavailable(f"HTTP 429 out of credits: {message}", 3600)  # NaraRouter's free allowance
                if r.status_code == 429 and not (meta.get("provider_name") or "upstream" in message.lower()):
                    # The key's own limit (per minute, or OpenRouter's free-models-per-day): the pool
                    # rests it a minute, or an hour when the message names a daily limit.
                    raise KeyUnavailable(f"HTTP 429: {message}", None)
                # This model is busy upstream, unknown, or refused the request (400/404/5xx): next model.
                failures.append(f"{model}: HTTP {r.status_code} {message[:160]}")
            # Not RateLimited: retrying a minute later would spend the small free quota on the same failures.
            raise LLMError(f"every {self.name} model failed on {slot.label}: " + " | ".join(failures))

        return call_with_keys(self.pool, call, _is_key_unavailable)


def FreeModelProvider(http: httpx.Client | None = None) -> OpenAICompatProvider:
    s = get_settings()
    return OpenAICompatProvider(
        "freemodel",
        s.freemodel_base_url,
        s.freemodel_keys,
        s.freemodel_rpm,
        s.freemodel_model_list("fast"),
        s.freemodel_model_list("smart"),
        s.freemodel_timeout,
        http=http,
    )


def BynaraProvider(http: httpx.Client | None = None) -> OpenAICompatProvider:
    s = get_settings()
    return OpenAICompatProvider(
        "bynara",
        s.bynara_base_url,
        s.bynara_keys,
        s.bynara_rpm,
        s.bynara_model_list("fast"),
        s.bynara_model_list("smart"),
        s.bynara_timeout,
        http=http,
    )


def TokenHarborProvider(http: httpx.Client | None = None) -> OpenAICompatProvider:
    s = get_settings()
    return OpenAICompatProvider(
        "tokenharbor",
        s.tokenharbor_base_url,
        s.tokenharbor_keys,
        s.tokenharbor_rpm,
        s.tokenharbor_model_list("fast"),
        s.tokenharbor_model_list("smart"),
        s.tokenharbor_timeout,
        http=http,
    )


def OpenRouterProvider(http: httpx.Client | None = None) -> OpenAICompatProvider:
    s = get_settings()
    return OpenAICompatProvider(
        "openrouter",
        "https://openrouter.ai/api/v1",
        s.openrouter_keys,
        s.openrouter_rpm,
        s.openrouter_model_list("fast"),
        s.openrouter_model_list("smart"),
        s.openrouter_timeout,
        headers={"X-Title": "NewsAI"},  # app name shown in OpenRouter's usage pages
        http=http,
    )
