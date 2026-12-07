"""Meeting / program transcript -> postable news draft.

The transcript is cleaned (caption timestamps removed), split into parts and stored as "manual" raw
articles under an internal source, so the normal writer chain runs on it unchanged: per-part fact sheets
-> original article -> originality gate against the transcript -> fact check -> images. The parts are
never fetched, extracted or clustered by the pipeline, and they show as the draft's sources in Review.
"""

from __future__ import annotations

import html
import io
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GeneratedArticle, RawArticle, Source
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active
from app.services.writer import MAX_SOURCE_CHARS, generate_from_sources

INTERNAL_SOURCE_URL = "internal://transcripts"
INTERNAL_SOURCE_NAME = "Submitted transcript"
PART_CHARS = MAX_SOURCE_CHARS  # each part fits one fact-extraction call
MAX_PARTS = 8
MAX_TRANSCRIPT_CHARS = PART_CHARS * MAX_PARTS  # ~72k characters, about 12,000 words or 80 minutes of talk
MIN_TRANSCRIPT_CHARS = 200

_CUE_TIMING = re.compile(r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->\s*(\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}.*$")
_VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>(.*?)(?:</v>|$)")
_TAG = re.compile(r"</?[^>]+>")


class TranscriptError(ValueError):
    """The transcript can't be used as given (empty, too long, unreadable file). Message is user-facing."""


@dataclass
class EventDetails:
    title: str | None = None
    organization: str | None = None
    event_date: date | None = None
    location: str | None = None

    def describe(self) -> str | None:
        bits = [self.title and f'"{self.title}"', self.organization and f"hosted by {self.organization}",
                self.location and f"in {self.location}", self.event_date and f"on {self.event_date:%B} {self.event_date.day}, {self.event_date.year}"]
        text = " ".join(b for b in bits if b)
        return f"The transcript is from {text}." if text else None


def clean_transcript(raw: str) -> str:
    """Strip WebVTT/SRT scaffolding (headers, cue numbers, timings, styling tags); keep speaker labels."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("﻿", "")
    lines = text.split("\n")
    is_captions = any(_CUE_TIMING.match(line) for line in lines[:200])
    out: list[str] = []
    skip_block = False
    for i, line in enumerate(lines):
        s = line.strip()
        if is_captions:
            if s.upper().startswith("WEBVTT") or s.startswith(("NOTE", "STYLE", "REGION")):
                skip_block = True  # header/comment block runs until the next blank line
                continue
            if skip_block:
                skip_block = bool(s)
                continue
            if _CUE_TIMING.match(s):
                continue
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if s.isdigit() and _CUE_TIMING.match(nxt):
                continue  # SRT cue number
            if s and not s.isdigit() and _CUE_TIMING.match(nxt):
                continue  # VTT cue identifier
            s = _VOICE.sub(lambda m: f"{m.group(1).strip()}: {m.group(2)}", s)
            s = html.unescape(_TAG.sub("", s)).strip()
        out.append(s)
    cleaned = "\n".join(out)
    if is_captions:
        # Caption cues break sentences across lines; rejoin, keeping "Speaker:" turns on their own line.
        cleaned = re.sub(r"\n{2,}", "\n", cleaned)
        merged: list[str] = []
        for line in cleaned.split("\n"):
            if not line:
                continue
            starts_turn = bool(re.match(r"^[A-Z][\w .'-]{0,40}:\s", line))
            if merged and not starts_turn:
                merged[-1] += " " + line
            else:
                merged.append(line)
        cleaned = "\n".join(merged)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", cleaned)).strip()


def docx_text(data: bytes) -> str:
    """Plain text of a .docx (paragraphs and table cells), with no extra dependency."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 30_000_000:
                raise TranscriptError("That Word file is too large to read.")
            xml = z.read(info).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError) as e:
        raise TranscriptError("That file isn't a readable Word (.docx) document.") from e
    xml = re.sub(r"<w:tab/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    xml = re.sub(r"</w:p>", "\n", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml)).strip()


def split_parts(text: str, size: int = PART_CHARS) -> list[str]:
    """Split at paragraph, then line, then sentence boundaries so no part exceeds `size` characters."""
    parts: list[str] = []
    buf = ""
    for block in re.split(r"(\n+)", text):
        if len(block) > size:  # one enormous paragraph: fall back to sentences
            for sentence in re.split(r"(?<=[.!?])\s+", block):
                while len(sentence) > size:
                    parts.append(sentence[:size])
                    sentence = sentence[size:]
                if len(buf) + len(sentence) + 1 > size:
                    parts.append(buf.strip())
                    buf = ""
                buf += sentence + " "
            continue
        if len(buf) + len(block) > size:
            parts.append(buf.strip())
            buf = ""
        buf += block
    if buf.strip():
        parts.append(buf.strip())
    return [p for p in parts if p]


def check_length(text: str) -> None:
    if len(text) < MIN_TRANSCRIPT_CHARS:
        raise TranscriptError(f"The transcript is too short to write a story from (under {MIN_TRANSCRIPT_CHARS} characters).")
    if len(text) > MAX_TRANSCRIPT_CHARS:
        raise TranscriptError(
            f"The transcript is {len(text):,} characters; the limit is {MAX_TRANSCRIPT_CHARS:,} (about 80 minutes of talk). "
            "Trim it to the part you want covered, or split it into two stories."
        )


def internal_source(db: Session) -> Source:
    src = db.scalar(select(Source).where(Source.url == INTERNAL_SOURCE_URL))
    if src is None:
        src = Source(name=INTERNAL_SOURCE_NAME, type="manual", url=INTERNAL_SOURCE_URL, active=False, category="General")
        db.add(src)
        db.flush()
    return src


def _extract_part_facts(db: Session, part: str, n: int, total: int, event: EventDetails, label: str = "TRANSCRIPT PART") -> dict:
    prompt = get_active(db, "transcript_facts")
    header = f"{label} {n} of {total}\n"
    if event.describe():
        header += f"EVENT: {event.describe()}\n"
    facts, model = get_router().complete_json("facts", prompt.system, f"{header}\n{part}")
    facts["_model"] = model
    facts["_prompt"] = f"transcript_facts v{prompt.version}"
    return facts


def draft_from_transcript(
    db: Session,
    transcript: str,
    *,
    event: EventDetails,
    style_note: str | None = None,
    provided_images: list[dict] | None = None,
) -> GeneratedArticle:
    text = clean_transcript(transcript)
    check_length(text)
    parts = split_parts(text)
    if len(parts) > MAX_PARTS:  # only possible with pathological line lengths; check_length covers the norm
        raise TranscriptError("The transcript is too long. Trim it to the part you want covered.")
    name = event.title or "Transcript"
    sections = [(name if len(parts) == 1 else f"{name} (part {i} of {len(parts)})", part) for i, part in enumerate(parts, 1)]
    return draft_from_sections(db, sections, event=event, style_note=style_note, provided_images=provided_images)


def draft_from_sections(
    db: Session,
    sections: list[tuple[str, str]],
    *,
    event: EventDetails,
    style_note: str | None = None,
    provided_images: list[dict] | None = None,
    extra_facts: list[str] | None = None,
    on_step=None,
) -> GeneratedArticle:
    """Write a draft from (title, text) sections, each at most PART_CHARS long: transcript parts and, from a
    workspace, event documents too. Each section becomes a stored "manual" source with its own fact sheet;
    `extra_facts` (event details, confirmed speakers) join the first fact sheet so the fact check can trace them."""
    src = internal_source(db)
    batch = uuid.uuid4().hex[:12]
    when = datetime.combine(event.event_date, time(12), tzinfo=timezone.utc) if event.event_date else None
    articles: list[RawArticle] = []
    for i, (title, part) in enumerate(sections, start=1):
        a = RawArticle(
            source_id=src.id,
            url=f"{INTERNAL_SOURCE_URL}/{batch}/part-{i}",
            title=title[:500],
            author=event.organization,
            published_at=when,
            text=part,
            status="manual",
        )
        a.source = src
        db.add(a)
        articles.append(a)
    db.flush()

    facts_first = [f for f in [event.describe(), *(extra_facts or [])] if f]
    try:
        for i, a in enumerate(articles, start=1):
            if on_step:
                on_step(f"reading part {i} of {len(articles)}")
            facts = _extract_part_facts(db, a.text or "", i, len(articles), event)
            if i == 1 and facts_first:
                # Event details are facts too: the fact check must be able to trace them to a source.
                facts["facts"] = [*facts_first, *(facts.get("facts") or [])]
            a.facts = facts
        db.flush()
        if on_step:
            on_step("writing")
        return generate_from_sources(
            db, articles, style_note=style_note, writer_prompt="transcript_writer", provided_images=provided_images
        )
    except LLMError:
        db.rollback()  # drop the stored parts too, so a retry starts clean
        raise
