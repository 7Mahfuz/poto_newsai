from __future__ import annotations

from app.config import get_settings
from app.services.llm.keypool import KeyPool
from app.services.llm.router import call_with_keys


def _is_429(e: Exception) -> bool:
    import groq

    return isinstance(e, groq.RateLimitError)


class GroqProvider:
    name = "groq"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.pool = KeyPool(self.settings.groq_keys, self.settings.groq_rpm)
        self._clients: dict[int, object] = {}
        self.last_model = self.settings.groq_model_fast

    def available(self) -> bool:
        return len(self.pool) > 0

    def _client(self, slot):
        if slot.index not in self._clients:
            from groq import Groq

            # Retries are handled by the key pool and router, so failover is quick.
            self._clients[slot.index] = Groq(api_key=slot.key, max_retries=0, timeout=60)
        return self._clients[slot.index]

    def complete(self, system: str, user: str, *, model_tier: str, json_mode: bool, temperature: float) -> str:
        model = self.settings.groq_model_smart if model_tier == "smart" else self.settings.groq_model_fast
        self.last_model = model
        kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}

        def call(slot):
            resp = self._client(slot).chat.completions.create(
                model=model,
                temperature=temperature,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                **kwargs,
            )
            text = resp.choices[0].message.content
            if not text:
                raise ValueError("Groq returned an empty response")
            return text

        return call_with_keys(self.pool, call, _is_429)
