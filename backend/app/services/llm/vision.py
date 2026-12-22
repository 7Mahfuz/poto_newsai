"""Read pictures and scanned documents with Gemini: agendas, slides, flyers, name badges, scanned PDFs.

The text is read once, when the file is attached, and kept with it. After that every AI service (also the
text-only ones) can use what the picture says.
"""

from __future__ import annotations

import logging

from app.config import get_settings
from app.services.llm.router import LLMError, RateLimited, call_with_keys, get_router

log = logging.getLogger(__name__)

MAX_INLINE_BYTES = 18 * 1024 * 1024  # Gemini takes up to 20 MB per request, prompt included

READ_IMAGE = """You help a news editor. Read this picture from an event, interview or press kit.
1. Write out ALL text in it exactly as written: titles, names, job titles, organizations, times, dates,
   places, numbers, agenda items. Keep the order and layout (one item per line).
2. Then, after a line "WHAT IT SHOWS:", describe in 1-3 plain sentences what the picture shows (for example
   "a panel of four people on a stage under a TEDCO banner"). Never guess who people are from their faces;
   name someone only if a caption or badge in the picture says who they are.
Return plain text only."""

READ_DOCUMENT = """You help a news editor. This is a scanned or image-only document (agenda, program, press
release, speaker bios). Write out ALL its text exactly as written, page by page, keeping headings, lists and
tables readable (one row per line, cells separated by " | "). Do not summarize or leave anything out.
Return plain text only."""


class VisionError(LLMError):
    pass


def _claude(data: bytes, mime: str, document: bool) -> tuple[str, str] | None:
    """Claude reads it first when "Workspace assistant" is switched on in Settings > Claude (paid); None: use Gemini."""
    from app.services import claude

    if not claude.configured() or not claude.task_wants_claude("workspace_chat"):
        return None
    try:
        return claude.read_file(data, mime, READ_DOCUMENT if document else READ_IMAGE, document=document)
    except claude.ClaudeError as e:  # switched off, limit used up or an error: Gemini reads it
        log.info("Claude couldn't read a %s, using Gemini: %s", mime, e)
        return None


def read(data: bytes, mime: str, *, document: bool = False) -> tuple[str, str]:
    """(text, "gemini:model" or "claude:model"). Raises VisionError with a plain-language reason when it can't be read."""
    if len(data) > MAX_INLINE_BYTES:
        raise VisionError(f"The file is over {MAX_INLINE_BYTES // 1024 // 1024} MB, too large for the AI to look at.")
    by_claude = _claude(data, mime, document)
    if by_claude is not None:
        return by_claude
    provider = get_router().providers.get("gemini")
    if provider is None or not provider.available():
        raise VisionError("Reading pictures needs Gemini (GEMINI_API_KEYS on the server), which isn't set up.")
    from google.genai import types

    from app.services.llm.gemini import _is_429

    model = get_settings().gemini_model
    config = types.GenerateContentConfig(system_instruction=READ_DOCUMENT if document else READ_IMAGE, temperature=0.0)
    contents = [types.Part.from_bytes(data=data, mime_type=mime), "Read this file."]

    def call(slot):
        resp = provider._client(slot).models.generate_content(model=model, contents=contents, config=config)
        return (resp.text or "").strip()

    try:
        text = call_with_keys(provider.pool, call, _is_429)
    except RateLimited as e:
        raise VisionError("The AI that reads pictures is busy (free daily limit). Try again later.") from e
    except Exception as e:  # noqa: BLE001 - SDK errors vary
        log.warning("Gemini couldn't read a %s: %s", mime, e)
        raise VisionError(f"The AI couldn't read this file ({type(e).__name__}).") from e
    if not text:
        raise VisionError("The AI found no text in this file.")
    return text, f"gemini:{model}"
