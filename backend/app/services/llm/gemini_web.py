"""Our own OpenAI-style Gemini web API (the "gemini webapi client" .NET server), tried before the paid APIs.

    GEMINI_WEB_URL=https://example.com/v1      GEMINI_WEB_KEY=sk-gemini-...

It runs on a Gemini web account, so there is no billing, but it is slower (15-40 s a reply), takes at
most two requests at a time, has no real JSON mode (JSON is asked for in words) and ignores temperature.
When its key expires (401), its Google cookies expire (503), it is rate-limited (429) or it can't be
reached, the key is benched and the router falls back to Gemini / Groq. Update GEMINI_WEB_KEY in .env
and restart the API to bring it back.
"""

from __future__ import annotations

import threading

import httpx

from app.config import get_settings
from app.services.llm.keypool import KeyPool
from app.services.llm.router import call_with_keys

# How long to bench the key, by HTTP status (seconds). None = the key pool decides from the message.
_REST = {
    401: 3600,  # wrong or expired key: needs a new GEMINI_WEB_KEY in .env (and a restart)
    403: 3600,  # account disabled / owner-only
    429: None,  # account usage limit: a minute, or an hour for daily limits
    503: 600,  # Google cookies expired on the server: the owner has to renew them
}
_NETWORK_REST = 300  # server down or too slow: try it again in 5 minutes


class GeminiWebUnavailable(Exception):
    """The web API can't answer right now; `rest_seconds` tells the key pool how long to bench the key."""

    def __init__(self, message: str, rest_seconds: float | None):
        super().__init__(message)
        self.rest_seconds = rest_seconds


def _is_unavailable(e: Exception) -> bool:
    return isinstance(e, GeminiWebUnavailable)


def _error_message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message") or r.text)[:200]
    except ValueError:
        return r.text[:200]


class GeminiWebProvider:
    name = "gemini_web"

    def __init__(self, http: httpx.Client | None = None) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.gemini_web_url.strip().rstrip("/")
        key = self.settings.gemini_web_key.strip()
        self.pool = KeyPool([key] if self.base_url and key else [], self.settings.gemini_web_rpm)
        self.last_model = self.settings.gemini_web_model
        self._http = http
        self._lock = threading.Lock()

    def available(self) -> bool:
        return len(self.pool) > 0

    def _client(self) -> httpx.Client:
        with self._lock:
            if self._http is None:
                self._http = httpx.Client(timeout=httpx.Timeout(self.settings.gemini_web_timeout, connect=15))
            return self._http

    def complete(self, system: str, user: str, *, model_tier: str, json_mode: bool, temperature: float) -> str:
        model = self.settings.gemini_web_model
        body: dict = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        def call(slot):
            try:
                r = self._client().post(
                    f"{self.base_url}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {slot.key}"},
                )
            except httpx.TransportError as e:  # includes timeouts
                raise GeminiWebUnavailable(f"can't reach the web API: {type(e).__name__}", _NETWORK_REST) from e
            if r.status_code in _REST:
                raise GeminiWebUnavailable(f"HTTP {r.status_code}: {_error_message(r)}", _REST[r.status_code])
            if r.status_code >= 500:
                raise GeminiWebUnavailable(f"HTTP {r.status_code}: {_error_message(r)}", _NETWORK_REST)
            if r.status_code != 200:
                raise ValueError(f"web API answered HTTP {r.status_code}: {_error_message(r)}")
            data = r.json()
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            if not text.strip():
                raise ValueError("the web API returned an empty response")
            self.last_model = data.get("model") or model
            return text

        return call_with_keys(self.pool, call, _is_unavailable)
