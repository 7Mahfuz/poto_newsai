"""Speech to text for the Record & transcribe page.

Groq's hosted Whisper goes first: it is built for transcription, fast, and on the free tier. When Groq is
not configured or every key is rate-limited, Gemini transcribes the audio instead (it also understands
speech, and labels speakers when asked). Both reuse the providers' key pools, so pacing and key rotation
work as they do for text calls.
"""

from __future__ import annotations

import logging

from app.config import get_settings
from app.services.llm.router import LLMError, RateLimited, call_with_keys, get_router

log = logging.getLogger(__name__)

# Groq's free tier accepts files up to 25 MB; Gemini takes up to 20 MB inline. Stay under both.
MAX_AUDIO_BYTES = 19 * 1024 * 1024
# Whisper reads at most 224 tokens of prompt; a short vocabulary list is all it needs.
MAX_HINT_CHARS = 600

AUDIO_TYPES = {
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "opus": "audio/ogg",
    "mp3": "audio/mpeg",
    "mpeg": "audio/mpeg",
    "mpga": "audio/mpeg",
    "m4a": "audio/mp4",
    "mp4": "audio/mp4",
    "aac": "audio/aac",
    "wav": "audio/wav",
    "flac": "audio/flac",
}

GEMINI_INSTRUCTION = """Transcribe this audio recording word for word.
- Write what is said, in the language it is spoken. Do not summarize, translate, or leave parts out.
- When more than one person speaks, start each change of speaker on a new line with a label such as
  "Speaker 1:". Use a real name only when a speaker says it or is introduced by it.
- Use normal punctuation and start a new paragraph when the topic changes.
- Mark words you cannot make out as [inaudible]. Return the transcript text only, with no comments."""


class SpeechError(LLMError):
    """No provider could transcribe the audio (service missing, rate-limited or failing)."""


class BadAudio(SpeechError):
    """The audio itself can't be used: empty, too large, or not audio. The editor has to change it."""


def audio_type(filename: str, declared: str | None) -> str:
    """The audio MIME type to send, from the browser's declared type or else the file extension."""
    base = (declared or "").split(";", 1)[0].strip().lower()
    if base.startswith("audio/") or base == "video/webm" or base == "video/mp4":
        return base.replace("video/", "audio/")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in AUDIO_TYPES:
        return AUDIO_TYPES[ext]
    raise BadAudio("That file doesn't look like audio. Use an MP3, M4A, WAV, WebM, OGG or FLAC recording.")


def _filename_for(mime: str, filename: str) -> str:
    """Whisper decides the format from the extension, so make sure the name has the right one."""
    want = next((ext for ext, t in AUDIO_TYPES.items() if t == mime), "webm")
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    return f"{stem or 'recording'}.{want}"


def _hint(vocabulary: list[str]) -> str | None:
    words: list[str] = []
    total = 0
    for w in vocabulary:
        w = w.strip()
        if w and w not in words and total + len(w) + 2 <= MAX_HINT_CHARS:
            words.append(w)
            total += len(w) + 2
    return ", ".join(words) or None


def _groq(audio: bytes, filename: str, mime: str, hint: str | None, language: str | None) -> tuple[str, str]:
    provider = get_router().providers.get("groq")
    if provider is None or not provider.available():
        raise SpeechError("groq: not configured")
    model = get_settings().groq_whisper_model
    clients: dict[int, object] = {}

    def call(slot):
        from groq import Groq

        client = clients.setdefault(slot.index, Groq(api_key=slot.key, max_retries=0, timeout=180))
        kwargs = {"prompt": hint} if hint else {}
        if language:
            kwargs["language"] = language
        resp = client.audio.transcriptions.create(
            file=(_filename_for(mime, filename), audio), model=model, response_format="json", temperature=0.0, **kwargs
        )
        return (getattr(resp, "text", None) or "").strip()

    from app.services.llm.groq_provider import _is_429

    return call_with_keys(provider.pool, call, _is_429), f"groq:{model}"


def _gemini(audio: bytes, mime: str, hint: str | None, language: str | None) -> tuple[str, str]:
    provider = get_router().providers.get("gemini")
    if provider is None or not provider.available():
        raise SpeechError("gemini: not configured")
    from google.genai import types

    from app.services.llm.gemini import _is_429

    model = get_settings().gemini_model
    instruction = GEMINI_INSTRUCTION
    if hint:
        instruction += f"\nNames and terms that may be spoken (spell them exactly like this): {hint}"
    if language:
        instruction += f"\nThe recording is in this language: {language}."
    config = types.GenerateContentConfig(system_instruction=instruction, temperature=0.0)
    contents = [types.Part.from_bytes(data=audio, mime_type=mime), "Transcribe this recording."]

    def call(slot):
        resp = provider._client(slot).models.generate_content(model=model, contents=contents, config=config)
        return (resp.text or "").strip()

    return call_with_keys(provider.pool, call, _is_429), f"gemini:{model}"


def transcribe(
    audio: bytes, filename: str, mime: str, vocabulary: list[str] | None = None, language: str | None = None
) -> tuple[str, str]:
    """(transcript text, "provider:model"). Raises SpeechError when no provider could transcribe it."""
    if not audio:
        raise BadAudio("The recording is empty.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise BadAudio(
            f"The audio is {len(audio) / 1024 / 1024:.0f} MB; the limit is {MAX_AUDIO_BYTES // 1024 // 1024} MB per file. "
            "Record it on this page instead (it sends long recordings in short parts), or split the file."
        )
    hint = _hint(vocabulary or [])
    errors: list[str] = []
    for name, run in (
        ("groq", lambda: _groq(audio, filename, mime, hint, language)),
        ("gemini", lambda: _gemini(audio, mime, hint, language)),
    ):
        try:
            text, model = run()
        except SpeechError as e:
            errors.append(str(e))
            continue
        except RateLimited as e:
            errors.append(f"{name}: rate limited ({e})")
            continue
        except Exception as e:  # noqa: BLE001 - provider SDK errors vary
            log.warning("Transcription with %s failed: %s", name, e)
            errors.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
            continue
        return text, model
    if all("not configured" in e for e in errors):
        raise SpeechError("No speech-to-text service is set up. Add GROQ_API_KEYS (or GEMINI_API_KEYS) on the server.")
    raise SpeechError("The recording couldn't be transcribed: " + " | ".join(errors))
