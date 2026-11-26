"""Editorial guard rails shared by the review endpoints: what makes a draft risky to approve, and keeping
the automatic checks honest after a human edits the text."""

from __future__ import annotations

from datetime import datetime, timezone

from app.config import get_settings
from app.models import GeneratedArticle
from app.services import originality

# Machine-readable risk codes; the UI maps them to friendly text.
FACT_FAIL = "fact_check_failed"
FACT_STALE = "fact_check_stale"
TOO_CLOSE = "too_close_to_source"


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
    return risks


def recheck_originality(a: GeneratedArticle) -> None:
    """Re-score the (edited) body against the sources. Cheap: no LLM call."""
    old = a.originality_detail or {}
    threshold = old.get("threshold", get_settings().originality_max_overlap)
    score, detail = originality.check(a.body_md, {s.id: s.text or "" for s in a.sources})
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
