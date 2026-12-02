"""Record & transcribe: master corrections, AI polish and AI edits of a transcript.

Master corrections are the newsroom's list of words speech recognition keeps getting wrong
("Potomac 24" -> "Potomac24", "Ted Co" -> "TEDCO"). They are:
  * sent to speech-to-text as spelling hints,
  * given to the AI in every polish and edit, and
  * applied word for word to every result afterwards, so the house spelling always wins.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import AppSetting
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active
from app.services.transcript import MAX_TRANSCRIPT_CHARS, split_parts

CORRECTIONS_KEY = "transcript_corrections"
MAX_CORRECTIONS = 300
MAX_TEXT_CHARS = MAX_TRANSCRIPT_CHARS  # same ceiling as the From transcript page (~80 min of talk)
POLISH_PART_CHARS = 10_000  # one polish call per part keeps each answer well inside output limits
PROMPT_CORRECTIONS = 150  # most corrections listed in a prompt (all of them are still applied afterwards)
# A polished part much shorter than the original means the AI summarized or cut it off: keep the original.
MIN_POLISH_RATIO = 0.6


class TextTooLong(ValueError):
    pass


def check_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise TextTooLong("There is no transcript text yet.")
    if len(text) > MAX_TEXT_CHARS:
        raise TextTooLong(
            f"The transcript is {len(text):,} characters; the AI can work on up to {MAX_TEXT_CHARS:,} at a time. "
            "Save it, then split it into two transcripts."
        )
    return text


# ---- Master corrections --------------------------------------------------------------------------------


def clean_corrections(items: list[dict]) -> list[dict]:
    """Strip blanks, drop rows with nothing to change, keep the first row for each heard phrase."""
    out: list[dict] = []
    seen: set[str] = set()
    for item in items:
        wrong = re.sub(r"\s+", " ", str(item.get("wrong") or "")).strip()
        right = re.sub(r"\s+", " ", str(item.get("right") or "")).strip()
        if not wrong or not right or wrong == right or wrong.lower() in seen:
            continue
        seen.add(wrong.lower())
        out.append({"wrong": wrong[:120], "right": right[:120]})
    return out[:MAX_CORRECTIONS]


def load_corrections(db: Session) -> list[dict]:
    row = db.get(AppSetting, CORRECTIONS_KEY)
    return clean_corrections(row.value) if row and isinstance(row.value, list) else []


def save_corrections(db: Session, items: list[dict]) -> list[dict]:
    cleaned = clean_corrections(items)
    row = db.get(AppSetting, CORRECTIONS_KEY)
    if row is None:
        db.add(AppSetting(key=CORRECTIONS_KEY, value=cleaned))
    else:
        row.value = cleaned
    db.commit()
    return cleaned


def _pattern(wrong: str) -> re.Pattern:
    # Whole words only ("Ted" must not change "Tedious"), but phrases with punctuation at the edges still match.
    left = r"(?<!\w)" if wrong[0].isalnum() else ""
    right = r"(?!\w)" if wrong[-1].isalnum() else ""
    return re.compile(left + re.escape(wrong) + right, re.IGNORECASE)


def apply_corrections(text: str, items: list[dict]) -> tuple[str, list[dict]]:
    """(corrected text, [{wrong, right, count}] for the rules that changed something)."""
    applied: list[dict] = []
    # Longest phrases first, so "Potomac 24 news" is fixed before a shorter "Potomac 24" rule touches it.
    for item in sorted(items, key=lambda c: len(c["wrong"]), reverse=True):
        pattern = _pattern(item["wrong"])
        # Count only real changes: "TEDCO" already spelled right is matched case-insensitively but not counted.
        count = sum(1 for m in pattern.finditer(text) if m.group(0) != item["right"])
        if count:
            text = pattern.sub(lambda _m, r=item["right"]: r, text)
            applied.append({**item, "count": count})
    return text, applied


def vocabulary(items: list[dict]) -> list[str]:
    """House spellings, for speech-to-text hints."""
    return list(dict.fromkeys(c["right"] for c in items))


def _corrections_block(items: list[dict]) -> str:
    if not items:
        return "CORRECTIONS: none"
    lines = "\n".join(f'- "{c["wrong"]}" -> "{c["right"]}"' for c in items[:PROMPT_CORRECTIONS])
    return f"CORRECTIONS (heard -> correct spelling):\n{lines}"


# ---- AI polish and edits -------------------------------------------------------------------------------


def _text_of(data: dict) -> str:
    text = str(data.get("text") or "").strip()
    if not text:
        raise LLMError("The AI returned an empty text")
    return text


def polish_transcript(db: Session, text: str) -> dict:
    """Clean punctuation, filler words and paragraphs, part by part, keeping every statement."""
    text = check_text(text)
    corrections = load_corrections(db)
    prompt = get_active(db, "transcript_polish")
    parts = split_parts(text, POLISH_PART_CHARS)
    out: list[str] = []
    notes: list[str] = []
    kept = 0
    model = ""
    for i, part in enumerate(parts, 1):
        user = f"PART {i} of {len(parts)}\n\n{_corrections_block(corrections)}\n\nTRANSCRIPT PART:\n{part}"
        data, model = get_router().complete_json("transcript_polish", prompt.system, user)
        polished = _text_of(data)
        if len(polished) < len(part) * MIN_POLISH_RATIO:
            out.append(part)  # the AI dropped content: keep the editor's words rather than lose them
            kept += 1
            continue
        out.append(polished)
        if data.get("summary_of_changes"):
            notes.append(str(data["summary_of_changes"]).strip())
    result, applied = apply_corrections("\n\n".join(out), corrections)
    summary = notes[0] if len(notes) == 1 else "Fixed punctuation, removed filler words and split into paragraphs."
    if kept:
        summary += f" {kept} of {len(parts)} part{'s' if len(parts) != 1 else ''} kept as they were, because the AI shortened them."
    return {"text": result, "summary_of_changes": summary, "model": model, "corrections": applied}


def revise_transcript(db: Session, text: str, instruction: str) -> dict:
    """Edit the transcript the way the editor asks in their own words."""
    text = check_text(text)
    instruction = instruction.strip()
    if not instruction:
        raise TextTooLong("Tell the AI what to change.")
    corrections = load_corrections(db)
    prompt = get_active(db, "transcript_revise")
    user = f"INSTRUCTION: {instruction}\n\n{_corrections_block(corrections)}\n\nTRANSCRIPT:\n{text}"
    data, model = get_router().complete_json("transcript_revise", prompt.system, user)
    result, applied = apply_corrections(_text_of(data), corrections)
    return {
        "text": result,
        "summary_of_changes": str(data.get("summary_of_changes") or "").strip() or "Edited as asked.",
        "model": model,
        "corrections": applied,
    }
