"""Live Event Desk: a recording made during an event, transcribed a minute at a time, with the AI flagging
newsworthy moments (announcements, numbers, quotes, decisions, claims to check) as they happen.

The recording is an ordinary workspace transcript (meta.live = true) that stays open until the editor ends it,
so everything the workspace does (speakers, quotes, chat, writing the article) works on it afterwards. Moments
are kept in the transcript's meta; quotes are checked against the transcript word for word.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Workspace, WorkspaceItem
from app.services import workspace as ws_svc
from app.services.llm.router import get_router
from app.services.prompts_store import get_active

KINDS = {"announcement", "number", "quote", "decision", "claim"}
MIN_NEW_CHARS = 60  # less than a sentence or two: nothing to look at yet
CONTEXT_CHARS = 1500
MAX_MOMENTS = 200


class LiveError(ValueError):
    """A message for the editor."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clock(seconds: float | None) -> str:
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def start(db: Session, ws: Workspace, *, speakers: bool = False, language: str | None = None, title: str | None = None) -> WorkspaceItem:
    for it in db.query(WorkspaceItem).filter_by(workspace_id=ws.id, kind="transcript", status="transcribing"):
        if (it.meta or {}).get("live"):
            return it  # one live recording per workspace at a time: carry on with it
    when = datetime.now()
    it = WorkspaceItem(
        workspace_id=ws.id, kind="transcript", title=(title or f"Live: {ws.event_title or ws.title} ({when:%b} {when.day}, {when:%H:%M})")[:300],
        filename=None, text="", status="transcribing", enabled=True,
        meta={"live": True, "parts_done": 0, "parts_total": None, "speakers": speakers, "language": language,
              "transcribed_with": [], "moments": [], "started_at": _now()},
    )
    db.add(it)
    ws.updated_at = datetime.now(timezone.utc)
    db.commit()
    return it


def live_item(db: Session, ws: Workspace, item_id: int) -> WorkspaceItem:
    it = db.get(WorkspaceItem, item_id)
    if it is None or it.workspace_id != ws.id or not (it.meta or {}).get("live"):
        raise LiveError("This live recording is gone. Start a new one.")
    return it


def append_note(db: Session, it: WorkspaceItem, text: str, at_seconds: float | None) -> str:
    """A line the reporter typed (or pasted) during the event, added to the transcript in time order."""
    if it.status != "transcribing":
        raise LiveError("This live recording has ended. Start a new one to add more.")
    line = f"[{clock(at_seconds)}] Note: {text.strip()}" if at_seconds is not None else text.strip()
    it.text = (it.text + "\n\n" + line).strip()
    db.commit()
    return line


def find_moments(db: Session, ws: Workspace, it: WorkspaceItem, new_text: str, at_seconds: float | None) -> list[dict]:
    """Ask the AI for the newsworthy moments in the text that just came in. Returns only the new ones."""
    if len(new_text.strip()) < MIN_NEW_CHARS:
        return []
    before = it.text[: max(0, len(it.text) - len(new_text))][-CONTEXT_CHARS:]
    prompt = get_active(db, "live_moments")
    user = (
        f"{ws_svc._event_block(ws)}\n\n{ws_svc._speakers_block(ws)}\n\n"
        f"JUST BEFORE (context only):\n{before or '(the start of the event)'}\n\nNEW:\n{new_text}"
    )
    data, model = get_router().complete_json("live_moments", prompt.system, user)
    found: list[dict] = []
    for m in (data.get("moments") or [])[:6]:
        if not isinstance(m, dict):
            continue
        kind = str(m.get("kind") or "").lower()
        text = str(m.get("text") or "").strip()
        if kind not in KINDS or len(text) < 8:
            continue
        try:
            score = max(1, min(5, int(m.get("score") or 3)))
        except (TypeError, ValueError):
            score = 3
        moment = {
            "id": uuid.uuid4().hex[:10], "kind": kind, "text": text[:600], "speaker": str(m.get("speaker") or "").strip()[:120],
            "why": str(m.get("why") or "").strip()[:160], "score": score, "time": clock(at_seconds) if at_seconds is not None else "",
            "starred": False, "model": model, "created_at": _now(),
        }
        if kind == "quote":
            check = ws_svc.verify_quote(text, [(0, it.text)])
            moment["check"] = check["check"]
            if check.get("time"):
                moment["time"] = check["time"]
            if check["check"] == "not_found":
                # Not word for word in the transcript: keep it as a paraphrase to check, never as a quote.
                moment["kind"], moment["why"] = "claim", (moment["why"] + " · not found word for word").strip(" ·")
        found.append(moment)
    if found:
        meta = dict(it.meta or {})
        meta["moments"] = (list(meta.get("moments") or []) + found)[-MAX_MOMENTS:]
        it.meta = meta
        db.commit()
    return found


def star(db: Session, it: WorkspaceItem, moment_id: str, starred: bool) -> dict:
    meta = dict(it.meta or {})
    moments = [dict(m) for m in meta.get("moments") or []]
    hit = next((m for m in moments if m.get("id") == moment_id), None)
    if hit is None:
        raise LiveError("That moment is gone. Refresh the page.")
    hit["starred"] = starred
    meta["moments"] = moments
    it.meta = meta
    db.commit()
    return hit


def finish(db: Session, it: WorkspaceItem) -> WorkspaceItem:
    meta = dict(it.meta or {})
    meta["ended_at"] = _now()
    it.meta = meta
    it.status = "ready" if (it.text or "").strip() else "failed"
    if it.status == "failed":
        meta["warning"] = "Nothing was recorded or typed, so there is no transcript."
        it.meta = meta
    db.commit()
    return it


def story_note(it: WorkspaceItem, extra: str | None = None) -> str | None:
    """The editor's starred moments become the writer's focus (in the order they happened)."""
    starred = [m for m in (it.meta or {}).get("moments") or [] if m.get("starred")]
    parts = []
    if starred:
        lines = [f"- ({m['kind']}{', ' + m['time'] if m.get('time') else ''}) {m['text']}" + (f" — {m['speaker']}" if m.get("speaker") else "") for m in starred[:12]]
        parts.append("Build the story around these moments the editor starred during the event (lead with the strongest; "
                     "claims marked 'claim' must be attributed, not stated as fact):\n" + "\n".join(lines))
    if extra and extra.strip():
        parts.append(extra.strip())
    return "\n\n".join(parts)[:2000] or None
