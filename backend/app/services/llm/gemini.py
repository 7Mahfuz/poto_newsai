from __future__ import annotations

from app.config import get_settings
from app.services.llm.keypool import KeyPool
from app.services.llm.router import call_with_keys


EMBED_BATCH = 100  # Gemini batchEmbedContents limit


def _is_429(e: Exception) -> bool:
    # 403 too: a key whose project has no free tier ("free tier is not available for this project")
    # is benched for an hour by the key pool, so the other keys keep working.
    return getattr(e, "code", None) in (429, 403)


class GeminiProvider:
    name = "gemini"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.pool = KeyPool(self.settings.gemini_keys, self.settings.gemini_rpm)
        self._clients: dict[int, object] = {}
        self.last_model = self.settings.gemini_model

    def available(self) -> bool:
        return len(self.pool) > 0

    def _client(self, slot):
        if slot.index not in self._clients:
            from google import genai
            from google.genai import types

            # v1 rejects system_instruction ("Developer instruction is not enabled for api version v1").
            self._clients[slot.index] = genai.Client(
                api_key=slot.key,
                # timeout is in milliseconds
                http_options=types.HttpOptions(api_version="v1beta", timeout=int(self.settings.gemini_timeout * 1000)),
            )
        return self._clients[slot.index]

    def complete(self, system: str, user: str, *, model_tier: str, json_mode: bool, temperature: float) -> str:
        from google.genai import types

        model = self.settings.gemini_model
        self.last_model = model
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json" if json_mode else None,
        )

        def call(slot):
            resp = self._client(slot).models.generate_content(model=model, contents=user, config=config)
            if not resp.text:
                raise ValueError("Gemini returned an empty response")
            return resp.text

        return call_with_keys(self.pool, call, _is_429)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed in batches: the API rejects more than EMBED_BATCH texts per request, and one oversized
        batch used to push the whole run onto the local fallback (splitting stories into two cluster sets)."""
        from google.genai import types

        config = types.EmbedContentConfig(task_type="CLUSTERING", output_dimensionality=self.settings.embedding_dim)
        out: list[list[float]] = []
        for i in range(0, len(texts), EMBED_BATCH):
            batch = texts[i : i + EMBED_BATCH]

            def call(slot, batch=batch):
                resp = self._client(slot).models.embed_content(
                    model=self.settings.gemini_embedding_model, contents=batch, config=config
                )
                return [list(e.values) for e in resp.embeddings]

            out.extend(call_with_keys(self.pool, call, _is_429))
        return out
