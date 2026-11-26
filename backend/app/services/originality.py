"""Originality gate: how much of the AI article's wording is copied from any single source.

We compare word 5-grams ("shingles"). Short attributed quotes are excluded, because quoting a
speaker word-for-word is expected. overlap = share of the article's 5-grams found in a source.
"""

from __future__ import annotations

import re

_QUOTE = re.compile(r"[\"“”][^\"“”]{0,200}[\"“”]")
_WORD = re.compile(r"[a-z0-9']+")
N = 5


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def shingles(text: str, n: int = N) -> set[tuple[str, ...]]:
    w = _words(text)
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


def copied_runs(generated: str, source: str, min_words: int = 8, limit: int = 5) -> list[str]:
    """Longest copied word runs (>= min_words), for showing the admin exactly what was reused."""
    gw, src = _words(generated), shingles(source, N)
    runs, i = [], 0
    while i <= len(gw) - N:
        if tuple(gw[i : i + N]) in src:
            j = i
            while j <= len(gw) - N and tuple(gw[j : j + N]) in src:
                j += 1
            run = gw[i : j + N - 1]
            if len(run) >= min_words:
                runs.append(" ".join(run))
            i = j + 1
        else:
            i += 1
    return sorted(runs, key=len, reverse=True)[:limit]


# Quoted words excluded from the comparison, at most: max(MIN, SHARE of the article). Beyond that, quotes
# count like any other text, so wrapping copied sentences in quotation marks can't hide them.
QUOTE_ALLOWANCE_MIN_WORDS = 40
QUOTE_ALLOWANCE_SHARE = 0.15


def strip_allowed_quotes(text: str) -> tuple[str, int]:
    """Remove short quotes up to the allowance. Returns (text, quoted words excluded)."""
    budget = max(QUOTE_ALLOWANCE_MIN_WORDS, int(len(_words(text)) * QUOTE_ALLOWANCE_SHARE))
    used, last, out = 0, 0, []
    for m in _QUOTE.finditer(text):
        n = len(_words(m.group(0)))
        if used + n > budget:
            continue
        used += n
        out.append(text[last : m.start()] + " ")
        last = m.end()
    out.append(text[last:])
    return "".join(out), used


def check(generated: str, sources: dict[int, str]) -> tuple[float, dict]:
    """Returns (originality score 0..1 where 1 = fully original, detail)."""
    text, quoted_words = strip_allowed_quotes(generated)
    gen = shingles(text)
    per_source: dict[str, dict] = {}
    worst = 0.0
    if gen:
        for sid, src_text in sources.items():
            if not src_text:
                continue
            overlap = len(gen & shingles(src_text)) / len(gen)
            worst = max(worst, overlap)
            per_source[str(sid)] = {
                "overlap": round(overlap, 4),
                "copied_runs": copied_runs(text, src_text) if overlap > 0.02 else [],
            }
    return round(1.0 - worst, 4), {
        "max_overlap": round(worst, 4),
        "per_source": per_source,
        "ngram": N,
        "quoted_words_excluded": quoted_words,
    }
