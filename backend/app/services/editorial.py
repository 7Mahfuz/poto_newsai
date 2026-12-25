"""Editorial guard rails shared by the review endpoints: what makes a draft risky to approve, and keeping
the automatic checks honest after a human edits the text."""

from __future__ import annotations

from datetime import datetime, timezone

from app.config import get_settings
from app.models import GeneratedArticle
from app.services import body_images, originality

# Machine-readable risk codes; the UI maps them to friendly text.
FACT_FAIL = "fact_check_failed"
FACT_STALE = "fact_check_stale"
TOO_CLOSE = "too_close_to_source"
IMAGE_RIGHTS = "image_rights_unconfirmed"


def chosen_image(a: GeneratedArticle) -> dict | None:
    """The picker entry for the draft's current image (None for an image that isn't in the list)."""
    if not a.image_url:
        return None
    return next((c for c in a.image_candidates or [] if c.get("url") == a.image_url), None)


def image_rights_unconfirmed(a: GeneratedArticle) -> bool:
    """The draft shows (as its main picture or inside the story) a photo that isn't free-licensed (an outlet's own, or an AI remake of one) and no
    editor has said the newsroom has rights to it."""
    used = body_images.urls(a.body_md)
    return any(not c.get("safe") and not c.get("rights_confirmed")
               for c in a.image_candidates or [] if c.get("url") and (c["url"] == a.image_url or body_images.has(used, c["url"])))


def confirm_image_rights(a: GeneratedArticle, editor: str | None = None, url: str | None = None) -> None:
    """Record that the newsroom has rights to the main picture, or the one at `url` (on its picker entry)."""
    url = url or a.image_url
    if not url:
        return
    stamp = {"rights_confirmed": True, "rights_confirmed_at": datetime.now(timezone.utc).isoformat()}
    if editor:
        stamp["rights_confirmed_by"] = editor
    # New list: JSON columns don't track in-place edits.
    a.image_candidates = [{**c, **stamp} if c.get("url") == url else c for c in a.image_candidates or []]


def review_risks(a: GeneratedArticle) -> list[str]:
    """Reasons a draft should not be approved/published without an explicit editor override."""
    risks = []
    fc = a.fact_check or {}
    if fc.get("verdict") == "fail":
        risks.append(FACT_FAIL)
    if fc.get("stale"):
        risks.append(FACT_STALE)
    if (a.originality_detail or {}).get("flagged"):
        risks.append(TOO_CLOSE)
    if image_rights_unconfirmed(a):
        risks.append(IMAGE_RIGHTS)
    return risks


def recheck_originality(a: GeneratedArticle) -> None:
    """Re-score the (edited) body against the sources. Cheap: no LLM call."""
    old = a.originality_detail or {}
    threshold = old.get("threshold", get_settings().originality_max_overlap)
    score, detail = originality.check(a.body_text, {s.id: s.text or "" for s in a.sources})
    detail["threshold"] = threshold
    detail["flagged"] = (1 - score) > threshold
    detail["rewritten"] = old.get("rewritten", False)
    detail["edited"] = True
    a.originality_score, a.originality_detail = score, detail


def mark_fact_check_stale(a: GeneratedArticle) -> None:
    """The fact check ran on text that no longer exists. Keep the old result for reference."""
    if a.fact_check is not None:
        a.fact_check = {**a.fact_check, "stale": True}  # new dict: JSON columns don't track in-place edits


def record_override(a: GeneratedArticle, action: str, risks: list[str], editor: str) -> None:
    overrides = list((a.fact_check or {}).get("overrides") or [])
    overrides.append({"action": action, "risks": risks, "by": editor, "at": datetime.now(timezone.utc).isoformat()})
    a.fact_check = {**(a.fact_check or {"verdict": "unknown", "unsupported": []}), "overrides": overrides}
