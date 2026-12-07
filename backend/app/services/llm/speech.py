"""Speech to text for the Record & transcribe page.

Groq's hosted Whisper goes first: it is built for transcription, fast, and on the free tier. When Groq is
not configured or every key is rate-limited, Gemini transcribes the audio instead (it also understands
speech, and labels speakers when asked). Both reuse the providers' key pools, so pacing and key rotation
work as they do for text calls.
"""

from __future__ import annotations

import logging
import re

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


GEMINI_SPEAKERS = """
- Start every change of speaker on a new line as "[M:SS] Label: words", where M:SS is the time from the
  start of THIS clip and Label is the speaker's name when known, otherwise "Speaker 1", "Speaker 2" ...
- Keep the same label for the same voice for the whole clip."""

# A new timed paragraph after this long a pause, or once a paragraph runs this long.
PAUSE_BREAK = 2.5
PARAGRAPH_SECONDS = 60
# Whisper "hears" words in music, applause and silence ("Thank you." stretched over 30 seconds). People speak
# 2-3 words a second; a long segment with almost no words, or punctuation only, is not speech.
FILLER_MIN_SECONDS = 10.0
FILLER_MAX_WORDS_PER_SECOND = 0.2
_TIME = re.compile(r"\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]")


def clock(seconds: float) -> str:
    """0:04:12 (always with hours, so times from different parts line up)."""
    s = max(0, int(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def is_filler(seg: dict) -> bool:
    """A segment Whisper made up over a stretch without speech (see FILLER_MIN_SECONDS)."""
    text = str(seg.get("text") or "").strip()
    if not re.search(r"\w", text):
        return True
    s0, s1 = float(seg.get("start") or 0.0), float(seg.get("end") or 0.0)
    span = s1 - s0
    return span >= FILLER_MIN_SECONDS and len(text.split()) / span < FILLER_MAX_WORDS_PER_SECOND


def paragraphs_from_segments(segments: list[dict], offset: float = 0.0) -> str:
    """Whisper segments -> paragraphs that each start with their time, e.g. "[0:10:05] We opened ..."."""
    out: list[str] = []
    buf: list[str] = []
    start = last_end = None
    for seg in segments:
        text = str(seg.get("text") or "").strip()
        if not text or is_filler(seg):
            continue
        s0 = float(seg.get("start") or 0.0)
        if buf and (s0 - (last_end or s0) >= PAUSE_BREAK or s0 - start >= PARAGRAPH_SECONDS):
            out.append(f"[{clock(start + offset)}] " + " ".join(buf))
            buf = []
        if not buf:
            start = s0
        buf.append(text)
        last_end = float(seg.get("end") or s0)
    if buf:
        out.append(f"[{clock(start + offset)}] " + " ".join(buf))
    return "\n\n".join(out)


def shift_times(text: str, offset: float) -> str:
    """Times Gemini wrote from the start of a clip -> times from the start of the whole recording."""

    def sub(m: re.Match) -> str:
        a, b, c = m.group(1), m.group(2), m.group(3)
        secs = int(a) * 3600 + int(b) * 60 + int(c) if c is not None else int(a) * 60 + int(b)
        return f"[{clock(secs + offset)}]"

    return _TIME.sub(sub, text)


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


def _groq(
    audio: bytes, filename: str, mime: str, hint: str | None, language: str | None, timed: bool = False, offset: float = 0.0
) -> tuple[str, str]:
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
            file=(_filename_for(mime, filename), audio),
            model=model,
            response_format="verbose_json" if timed else "json",
            temperature=0.0,
            **kwargs,
        )
        if timed:
            data = resp.to_dict() if hasattr(resp, "to_dict") else resp.model_dump()
            segments = data.get("segments") or []
            if segments:
                return paragraphs_from_segments(segments, offset)
        return (getattr(resp, "text", None) or "").strip()

    from app.services.llm.groq_provider import _is_429

    return call_with_keys(provider.pool, call, _is_429), f"groq:{model}"


def _gemini(
    audio: bytes,
    mime: str,
    hint: str | None,
    language: str | None,
    timed: bool = False,
    offset: float = 0.0,
    context: str | None = None,
) -> tuple[str, str]:
    provider = get_router().providers.get("gemini")
    if provider is None or not provider.available():
        raise SpeechError("gemini: not configured")
    from google.genai import types

    from app.services.llm.gemini import _is_429

    model = get_settings().gemini_model
    instruction = GEMINI_INSTRUCTION + (GEMINI_SPEAKERS if timed else "")
    if context:
        instruction += f"\n{context}"
    if hint:
        instruction += f"\nNames and terms that may be spoken (spell them exactly like this): {hint}"
    if language:
        instruction += f"\nThe recording is in this language: {language}."
    config = types.GenerateContentConfig(system_instruction=instruction, temperature=0.0)
    contents = [types.Part.from_bytes(data=audio, mime_type=mime), "Transcribe this recording."]

    def call(slot):
        resp = provider._client(slot).models.generate_content(model=model, contents=contents, config=config)
        return (resp.text or "").strip()

    text = call_with_keys(provider.pool, call, _is_429)
    return (shift_times(text, offset) if timed else text), f"gemini:{model}"


def transcribe(
    audio: bytes,
    filename: str,
    mime: str,
    vocabulary: list[str] | None = None,
    language: str | None = None,
    *,
    timed: bool = False,
    offset_seconds: float = 0.0,
    speakers: bool = False,
    speaker_context: str | None = None,
) -> tuple[str, str]:
    """(transcript text, "provider:model"). Raises SpeechError when no provider could transcribe it.

    timed: start paragraphs with their time ("[0:10:05] ..."), counted from `offset_seconds` (where this
    part starts in the whole recording). speakers: Gemini goes first, because it labels who is speaking
    (Whisper can't); `speaker_context` tells it the names and the end of the previous part, so the labels
    stay the same from part to part."""
    if not audio:
        raise BadAudio("The recording is empty.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise BadAudio(
            f"The audio is {len(audio) / 1024 / 1024:.0f} MB; the limit is {MAX_AUDIO_BYTES // 1024 // 1024} MB per file. "
            "Record it on this page instead (it sends long recordings in short parts), or split the file."
        )
    hint = _hint(vocabulary or [])
    errors: list[str] = []
    order = [
        ("groq", lambda: _groq(audio, filename, mime, hint, language, timed, offset_seconds)),
        ("gemini", lambda: _gemini(audio, mime, hint, language, timed, offset_seconds, speaker_context if speakers else None)),
    ]
    if speakers:
        order.reverse()
    for name, run in order:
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
