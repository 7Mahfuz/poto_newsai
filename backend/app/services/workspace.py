"""Editorial workspace: one conversation with the AI per event, interview or project.

Everything attached to a workspace (documents, pictures read as text, transcripts) is its MATERIAL. Each
chat answer, speaker list, quote list and article is written from that material, so the editor never has to
paste the agenda again. Materials are numbered M1, M2 ... in the order they were added; the AI cites them.

When the material is bigger than one AI call should read (a full day of recordings), only the passages most
related to the question are sent, plus the start of every material, and the answer says so.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import GeneratedArticle, Workspace, WorkspaceItem, WorkspaceMessage, utcnow
from app.services import body_images
from app.services.llm.router import LLMError, get_router
from app.services.prompts_store import get_active, house_system
from app.services.transcript import PART_CHARS, EventDetails, clean_transcript, split_parts
from app.services.writer import TONE_NOTES

HISTORY_CHARS = 40_000  # the conversation so far that goes with each question
CHUNK_CHARS = 3_000  # passage size when the material has to be shortened
MAX_ARTICLE_PARTS = 30  # ~270k characters: about four and a half hours of talk plus documents
MAX_MESSAGE_CHARS = 8_000

_STOP = set(
    """a an and are as at be but by for from has have he her his i in is it its of on or our she so that the their
    them they this to was we were what when where which who will with you your about can could did do does how
    into just more not now one out said say says than then there these those would also been being had may might
    me my no yes us very well like know think going get got want make really""".split()
)
_WORD = re.compile(r"[a-z0-9][a-z0-9'’-]*")
_TIME_MARK = re.compile(r"\[(\d{1,2}:\d{2}:\d{2})\]")
_FILLERS = re.compile(r"\b(um+|uh+|erm|you know|i mean)\b[,.]?\s*", re.I)


class WorkspaceError(ValueError):
    """Something the editor has to change (no material, too much material, story already approved)."""


# ---- Material ---------------------------------------------------------------------------------------------


def items_of(db: Session, ws: Workspace) -> list[WorkspaceItem]:
    return list(db.scalars(select(WorkspaceItem).where(WorkspaceItem.workspace_id == ws.id).order_by(WorkspaceItem.id)))


def numbered(db: Session, ws: Workspace) -> list[tuple[int, WorkspaceItem]]:
    """(M-number, item) for every item, numbered in the order they were added (numbers never shift when an
    item is switched off), but only the items the AI should read: switched on and with text."""
    return [(n, it) for n, it in enumerate(items_of(db, ws), 1) if it.enabled and (it.text or "").strip()]


def event_of(ws: Workspace) -> EventDetails:
    return EventDetails(
        title=ws.event_title or ws.title, organization=ws.organization, event_date=ws.event_date, location=ws.location
    )


def confirmed_speakers(ws: Workspace) -> list[dict]:
    return [s for s in (ws.speakers or []) if isinstance(s, dict) and str(s.get("name") or "").strip()]


def _speakers_block(ws: Workspace) -> str:
    rows = confirmed_speakers(ws)
    if not rows:
        return "SPEAKERS: none confirmed yet"
    lines = []
    for s in rows:
        label = f'{s["label"]} = ' if s.get("label") else ""
        role = f', {s["role"]}' if s.get("role") else ""
        lines.append(f"- {label}{s['name']}{role}")
    return "SPEAKERS (confirmed by the editor):\n" + "\n".join(lines)


def _event_block(ws: Workspace) -> str:
    rows = [
        ("Event", ws.event_title or ws.title),
        ("Host", ws.organization),
        ("Date", ws.event_date.isoformat() if ws.event_date else None),
        ("Place", ws.location),
    ]
    return "EVENT DETAILS:\n" + "\n".join(f"- {k}: {v}" for k, v in rows if v)


def _terms(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOP]


def build_materials(items: list[tuple[int, WorkspaceItem]], question: str, budget: int) -> tuple[str, list[dict]]:
    """The MATERIALS block, within `budget` characters, and which materials were shortened.

    Everything fits: all of it goes. Otherwise every material keeps its first passage (titles, introductions)
    and the rest of the budget goes to the passages that share the most rare words with the question."""

    def header(n: int, it: WorkspaceItem) -> str:
        bits = [it.kind]
        if it.kind == "transcript" and (it.meta or {}).get("duration_seconds"):
            bits.append(f"{round(it.meta['duration_seconds'] / 60)} min")
        return f"[M{n}: {it.title} ({', '.join(bits)})]"

    total = sum(len(it.text) + 80 for _, it in items)
    if total <= budget:
        return "\n\n".join(f"{header(n, it)}\n{it.text.strip()}" for n, it in items), []

    chunks: list[tuple[int, int, str]] = []  # (item position, chunk index, text)
    for pos, (_, it) in enumerate(items):
        for ci, part in enumerate(split_parts(it.text, CHUNK_CHARS)):
            chunks.append((pos, ci, part))
    q = Counter(_terms(question))
    df: Counter = Counter()
    chunk_terms = []
    for _, _, text in chunks:
        terms = Counter(_terms(text))
        chunk_terms.append(terms)
        df.update(terms.keys())
    n_chunks = len(chunks)

    def score(i: int) -> float:
        terms = chunk_terms[i]
        return sum(min(terms[t], 3) * math.log(1 + n_chunks / df[t]) * qn for t, qn in q.items() if t in terms)

    chosen: set[int] = {i for i, (_, ci, _) in enumerate(chunks) if ci == 0}
    used = sum(len(chunks[i][2]) + 10 for i in chosen) + sum(100 for _ in items)
    for i in sorted(range(n_chunks), key=lambda i: (-score(i), chunks[i][1])):
        if i in chosen:
            continue
        size = len(chunks[i][2]) + 10
        if used + size > budget:
            continue
        chosen.add(i)
        used += size

    out, trimmed = [], []
    for pos, (n, it) in enumerate(items):
        mine = [i for i in range(n_chunks) if chunks[i][0] == pos]
        kept = [i for i in mine if i in chosen]
        pieces, last = [], None
        for i in kept:
            if last is not None and chunks[i][1] != chunks[last][1] + 1:
                pieces.append("[...]")
            pieces.append(chunks[i][2])
            last = i
        if len(kept) < len(mine):
            pieces.append("[...]")
            share = sum(len(chunks[i][2]) for i in kept) / max(1, len(it.text))
            trimmed.append({"material": f"M{n}", "title": it.title, "kept_percent": round(share * 100)})
        out.append(f"{header(n, it)}\n" + "\n".join(pieces))
    return "\n\n".join(out), trimmed


def context(db: Session, ws: Workspace, question: str, *, house_style: bool = True) -> tuple[str, list[dict]]:
    budget = get_settings().workspace_context_chars
    materials, trimmed = build_materials(numbered(db, ws), question, budget)
    blocks = [_event_block(ws), _speakers_block(ws)]
    if (ws.notes or "").strip():
        blocks.append(f"BRIEF (from the editor):\n{ws.notes.strip()}")
    if house_style:
        blocks.append("HOUSE STYLE:\n" + house_system(get_active(db, "house_style").system))
    blocks.append("MATERIALS:\n" + (materials or "(nothing attached yet)"))
    return "\n\n".join(blocks), trimmed


# ---- Chat -------------------------------------------------------------------------------------------------


def messages_of(db: Session, ws: Workspace) -> list[WorkspaceMessage]:
    return list(
        db.scalars(select(WorkspaceMessage).where(WorkspaceMessage.workspace_id == ws.id).order_by(WorkspaceMessage.id))
    )


def _history(messages: list[WorkspaceMessage]) -> str:
    lines: list[str] = []
    used = 0
    for m in reversed(messages):
        who = "EDITOR" if m.role == "user" else "ASSISTANT"
        line = f"{who}: {m.content.strip()}"
        if used + len(line) > HISTORY_CHARS:
            lines.append("(earlier messages left out)")
            break
        lines.append(line)
        used += len(line)
    return "\n\n".join(reversed(lines))


def chat(db: Session, ws: Workspace, message: str) -> tuple[WorkspaceMessage, WorkspaceMessage]:
    """Answer the editor. Both turns are saved only when the AI answered, so a failed try can be resent."""
    message = message.strip()
    if not message:
        raise WorkspaceError("Type a message first.")
    ctx, trimmed = context(db, ws, message)
    history = _history(messages_of(db, ws))
    user = f"{ctx}\n\nCONVERSATION SO FAR:\n{history or '(this is the first message)'}\n\nMESSAGE:\n{message}"
    answer, model = get_router().complete_text("workspace_chat", get_active(db, "workspace_chat").system, user)
    asked = WorkspaceMessage(workspace_id=ws.id, role="user", kind="chat", content=message)
    reply = WorkspaceMessage(
        workspace_id=ws.id, role="assistant", kind="chat", content=answer, model=model, meta={"trimmed": trimmed} if trimmed else None
    )
    db.add_all([asked, reply])
    ws.updated_at = _now()
    db.commit()
    return asked, reply


def _now():
    return utcnow()


# ---- Speakers ---------------------------------------------------------------------------------------------


def suggest_speakers(db: Session, ws: Workspace) -> tuple[list[dict], str]:
    if not numbered(db, ws):
        raise WorkspaceError("Attach a transcript or the agenda first, so there is something to find speakers in.")
    ctx, _ = context(db, ws, "speaker introduce welcome panel moderator host name title", house_style=False)
    data, model = get_router().complete_json("workspace_extract", get_active(db, "workspace_speakers").system, ctx)
    out = []
    for s in data.get("speakers") or []:
        if not isinstance(s, dict):
            continue
        row = {k: str(s.get(k) or "").strip()[:200] for k in ("label", "name", "role", "evidence", "confidence")}
        if row["label"] or row["name"]:
            row["confidence"] = row["confidence"] if row["confidence"] in ("high", "medium", "low") else "low"
            out.append(row)
    return out, model


def clean_speakers(rows: list[dict]) -> list[dict]:
    out, seen = [], set()
    for r in rows:
        label = re.sub(r"\s+", " ", str(r.get("label") or "")).strip()[:60]
        name = re.sub(r"\s+", " ", str(r.get("name") or "")).strip()[:120]
        role = re.sub(r"\s+", " ", str(r.get("role") or "")).strip()[:200]
        key = (label.lower(), name.lower())
        if (label or name) and key not in seen:
            seen.add(key)
            out.append({"label": label, "name": name, "role": role})
    return out[:60]


def apply_speaker_names(db: Session, ws: Workspace) -> int:
    """Replace transcript labels ("Speaker 2:") with the confirmed names. Returns how many lines changed."""
    renames = [(s["label"], s["name"]) for s in confirmed_speakers(ws) if s.get("label") and s["label"] != s["name"]]
    if not renames:
        raise WorkspaceError("Confirm at least one speaker with both a transcript label (like Speaker 1) and a name.")
    changed = 0
    for it in items_of(db, ws):
        if it.kind != "transcript" or not it.text:
            continue
        text = it.text
        for label, name in sorted(renames, key=lambda r: len(r[0]), reverse=True):
            pattern = re.compile(r"(?m)(^|\]\s*)" + re.escape(label) + r"(?=\s*:)")
            text, n = pattern.subn(lambda m, name=name: m.group(1) + name, text)
            changed += n
        it.text = text
    db.commit()
    return changed


# ---- Quotes -----------------------------------------------------------------------------------------------


def _norm(text: str) -> str:
    text = _FILLERS.sub("", text.lower())
    text = re.sub(r"[‘’]", "'", text)
    return " ".join(re.sub(r"[^a-z0-9' ]+", " ", text).split())


def _grams(words: list[str], n: int = 4) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + n]) for i in range(max(1, len(words) - n + 1))}


def verify_quote(quote: str, transcripts: list[tuple[int, str]]) -> dict:
    """Is the quote really in a transcript? exact (word for word, fillers aside) / close (most of it) / not_found.
    Also returns the material and the time of the paragraph it's in."""
    q = _norm(quote)
    if not q:
        return {"check": "not_found"}
    qwords = q.split()
    best: dict = {"check": "not_found"}
    best_share = 0.0
    for n, text in transcripts:
        # Paragraphs keep their time marker, so a match can say when it was said.
        for para in re.split(r"\n\s*\n", text):
            p = _norm(_TIME_MARK.sub("", para))
            m = _TIME_MARK.search(para)
            if q in p:
                return {"check": "exact", "material": f"M{n}", "time": m.group(1) if m else ""}
            if len(qwords) >= 4:
                share = len(_grams(qwords) & _grams(p.split())) / len(_grams(qwords))
                if share > best_share:
                    best_share = share
                    best = {"material": f"M{n}", "time": m.group(1) if m else ""}
    if best_share >= 0.6:
        return {**best, "check": "close"}
    return {"check": "not_found"}


def pull_quotes(db: Session, ws: Workspace, focus: str | None) -> WorkspaceMessage:
    items = numbered(db, ws)
    transcripts = [(n, it.text) for n, it in items if it.kind == "transcript"]
    if not transcripts:
        raise WorkspaceError("There's no transcript yet. Add a recording or a transcript first.")
    focus = (focus or "").strip()
    ctx, trimmed = context(db, ws, focus or "said announced plan million funding startup", house_style=False)
    user = ctx + (f"\n\nFOCUS: {focus}" if focus else "")
    data, model = get_router().complete_json("workspace_extract", get_active(db, "workspace_quotes").system, user)
    quotes = []
    for q in data.get("quotes") or []:
        if not isinstance(q, dict) or not str(q.get("text") or "").strip():
            continue
        row = {k: str(q.get(k) or "").strip()[:1500] for k in ("text", "speaker", "role", "time", "material", "why")}
        found = verify_quote(row["text"], transcripts)
        row["check"] = found["check"]
        if found["check"] != "not_found":  # the transcript knows better than the AI where and when
            row["material"], row["time"] = found["material"], found["time"] or row["time"]
        quotes.append(row)
    if not quotes:
        raise LLMError("The AI found no quotes")
    exact = sum(1 for q in quotes if q["check"] == "exact")
    summary = f"{len(quotes)} quote{'s' if len(quotes) != 1 else ''}" + (f" about {focus}" if focus else "")
    summary += f". {exact} found word for word in the transcript"
    missing = sum(1 for q in quotes if q["check"] == "not_found")
    if missing:
        summary += f"; {missing} not found, check {'it' if missing == 1 else 'them'} against the recording before use"
    asked = WorkspaceMessage(workspace_id=ws.id, role="user", kind="quotes", content=f"Pull quotes{': ' + focus if focus else ''}")
    reply = WorkspaceMessage(
        workspace_id=ws.id, role="assistant", kind="quotes", content=summary + ".", model=model,
        meta={"quotes": quotes, "trimmed": trimmed} if trimmed else {"quotes": quotes},
    )
    db.add_all([asked, reply])
    ws.updated_at = _now()
    db.commit()
    return reply


# ---- Articles ---------------------------------------------------------------------------------------------


def style_note(db: Session, tone: str, note: str | None) -> str:
    bits = ["HOUSE STYLE:\n" + get_active(db, "house_style").system]
    if TONE_NOTES.get(tone):
        bits.append(TONE_NOTES[tone])
    if (note or "").strip():
        bits.append(f"From the editor: {note.strip()}")
    return "\n\n".join(bits)


def article_sections(db: Session, ws: Workspace) -> list[tuple[str, str]]:
    """(title, text) parts to write from: transcripts first, then documents, pictures and notes."""
    items = numbered(db, ws)
    if not items:
        raise WorkspaceError("There's nothing to write from yet. Attach a transcript, recording or document first.")
    ordered = [it for _, it in items if it.kind == "transcript"] + [it for _, it in items if it.kind != "transcript"]
    sections: list[tuple[str, str]] = []
    for it in ordered:
        text = clean_transcript(it.text) if it.kind == "transcript" else it.text
        parts = split_parts(text, PART_CHARS)
        what = "Transcript" if it.kind == "transcript" else "Event material (not spoken)"
        for i, part in enumerate(parts, 1):
            suffix = f" (part {i} of {len(parts)})" if len(parts) > 1 else ""
            sections.append((f"{what}: {it.title}{suffix}", part))
    if len(sections) > MAX_ARTICLE_PARTS:
        raise WorkspaceError(
            f"That's too much material for one article ({len(sections)} parts; the limit is {MAX_ARTICLE_PARTS}, "
            "about four and a half hours of talk). Switch off the materials this story doesn't need, then try again."
        )
    if sum(len(t) for _, t in sections) < 200:
        raise WorkspaceError("There's too little material to write an article from (under 200 characters).")
    return sections


def speaker_facts(ws: Workspace) -> list[str]:
    out = []
    for s in confirmed_speakers(ws):
        role = f", {s['role']}," if s.get("role") else ""
        out.append(f"{s['name']}{role} spoke at the event.")
    return out


def provided_images(db: Session, ws: Workspace, base_url: str) -> list[dict]:
    out = []
    for it in items_of(db, ws):
        if it.kind != "image" or not it.upload_id or not it.enabled:
            continue
        url = f"{base_url}/api/uploads/{it.upload_id}"
        out.append({
            "url": url, "thumb": url, "credit": "Photo provided to Potomac24", "caption": it.title, "link": url,
            "provider": "upload", "license": "Provided by the submitter", "safe": True,
        })
    return out[:5]


def record_article(db: Session, ws_id: int, article: GeneratedArticle) -> None:
    db.add(WorkspaceMessage(
        workspace_id=ws_id, role="assistant", kind="article", content=article.headline, article_id=article.id, model=article.model_used
    ))
    ws = db.get(Workspace, ws_id)
    if ws is not None:
        ws.updated_at = _now()
    db.commit()


def revise_draft(db: Session, ws: Workspace, article: GeneratedArticle, instruction: str) -> WorkspaceMessage:
    """Change a draft the way the editor asks. The text before the change is kept in the message, so it can be
    restored."""
    instruction = instruction.strip()
    if not instruction:
        raise WorkspaceError("Say what to change.")
    if article.status in ("approved", "published"):
        raise WorkspaceError(f"This story is {article.status}. Move it back to review on the Review page before changing it.")
    ctx, _ = context(db, ws, instruction)
    prompt = get_active(db, "polish")
    user = (
        f"INSTRUCTION: {instruction}\nUse only facts already in the article or in the MATERIALS below; never invent any.\n\n"
        f"ARTICLE BODY:\n{article.body_text}\n\n---\nFor reference only:\n{ctx}"
    )
    data, model = get_router().complete_json("polish", house_system(prompt.system), user)
    after = str(data.get("body_md") or "").strip()
    if not after:
        raise LLMError("The AI returned an empty text")
    before = article.body_md
    after = body_images.put_back(after, before)  # the pictures placed in the story stay
    article.body_md = after
    summary = str(data.get("summary_of_changes") or "").strip() or "Changed as asked."
    asked = WorkspaceMessage(workspace_id=ws.id, role="user", kind="revision", content=instruction, article_id=article.id)
    reply = WorkspaceMessage(
        workspace_id=ws.id, role="assistant", kind="revision", content=summary, model=model, article_id=article.id,
        meta={"before": before, "after": after, "headline": article.headline},
    )
    db.add_all([asked, reply])
    ws.updated_at = _now()
    db.commit()
    return reply


def restore_revision(db: Session, ws: Workspace, msg: WorkspaceMessage) -> GeneratedArticle:
    if msg.kind != "revision" or not msg.article_id or not (msg.meta or {}).get("before"):
        raise WorkspaceError("There is no earlier version saved with this message.")
    article = db.get(GeneratedArticle, msg.article_id)
    if article is None:
        raise WorkspaceError("That story was deleted.")
    if article.status in ("approved", "published"):
        raise WorkspaceError(f"This story is {article.status}. Move it back to review before restoring an earlier version.")
    article.body_md = msg.meta["before"]
    db.add(WorkspaceMessage(
        workspace_id=ws.id, role="assistant", kind="note", content="Restored the version from before this change.", article_id=article.id
    ))
    db.commit()
    return article
