"""Pictures an editor placed inside a story: markdown image lines in body_md, each a block of its own.

    ![what it shows](address "caption and credit")

The AI never sees them: they are taken out before a text is checked, polished or rewritten, and put back at about the
same place afterwards. frontend/src/lib/bodyImages.ts reads and writes the same lines.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

LINE = re.compile(r'^[ \t]*!\[([^\]\n]*)\]\((\S+?)(?:[ \t]+"([^"\n]*)")?\)[ \t]*$')
_BLANK = re.compile(r"\n(?:[ \t]*\n)+")


def parse(line: str) -> dict | None:
    """{"alt", "url", "caption"} of a picture line; None for any other line."""
    m = LINE.match(line)
    return {"alt": m.group(1), "url": m.group(2), "caption": m.group(3) or ""} if m else None


def split(body_md: str | None) -> tuple[list[str], list[tuple[int, str]]]:
    """(the text's blocks, [(how many of them come before the picture, its line)])."""
    texts: list[str] = []
    pictures: list[tuple[int, str]] = []
    for block in _BLANK.split((body_md or "").replace("\r\n", "\n").strip("\n")):
        lines: list[str] = []
        for line in block.split("\n"):
            if LINE.match(line):
                if lines:
                    texts.append("\n".join(lines))
                    lines = []
                pictures.append((len(texts), line.strip()))
            else:
                lines.append(line)
        if any(x.strip() for x in lines):
            texts.append("\n".join(lines))
    return texts, pictures


def strip(body_md: str | None) -> str:
    """The story's text without its pictures."""
    texts, pictures = split(body_md)
    return "\n\n".join(texts) if pictures else (body_md or "")


def same_text(a: str | None, b: str | None) -> bool:
    """Only pictures (or blank lines) differ: the checks on the text still hold."""
    return split(a)[0] == split(b)[0]


def put_back(new_text: str, old_body: str | None) -> str:
    """The old body's pictures in a rewritten text, each at about the same depth of the story."""
    old, pictures = split(old_body)
    if not pictures:
        return new_text
    texts, own = split(new_text)
    if own:  # already has pictures of its own: nothing was taken out
        return new_text
    n, m = len(old), len(texts)
    at: dict[int, list[str]] = {}
    for before, line in pictures:
        if n == m or before == 0:
            i = min(before, m)
        elif before >= n:
            i = m
        else:
            i = min(max(round(before * m / n), 1), max(m - 1, 0))
            if i and texts[i - 1].lstrip().startswith("#"):  # not between a subhead and its text
                i -= 1
        at.setdefault(i, []).append(line)
    out: list[str] = []
    for i in range(m + 1):
        out += at.get(i, [])
        if i < m:
            out.append(texts[i])
    return "\n\n".join(out)


def _key(url: str) -> str:
    return unquote(url)


def urls(body_md: str | None) -> set[str]:
    """Addresses of the placed pictures, comparable with has()."""
    return {_key(p["url"]) for _, line in split(body_md)[1] if (p := parse(line))}


def has(used: set[str], url: str | None) -> bool:
    return bool(url) and _key(url) in used
