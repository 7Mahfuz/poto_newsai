"""A drafted (AI-written) article as a printable PDF: headline, dek, photo with credit, text and sources.

Built with fpdf2's core fonts (no font files to ship). Those cover Latin-1, so typographic punctuation is
mapped to plain equivalents and anything else outside Latin-1 becomes "?".
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from datetime import datetime, timezone

import httpx
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.models import GeneratedArticle
from app.services import body_images
from app.services.fetch.http import check_url_allowed

MAX_IMAGE_BYTES = 8_000_000
MAX_IMAGE_HEIGHT = 100  # mm: a portrait photo must not fill the first page
ACCENT = (178, 74, 38)
INK = (28, 26, 23)
MUTED = (110, 104, 96)

_PUNCT = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "–": "-", "—": " - ", "−": "-", "‐": "-", "‑": "-",
    "…": "...", "•": "-", " ": " ", "​": "", " ": " ", " ": " ",
})
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_ITALIC = re.compile(r"(?<![*\w])\*(?!\*)([^*\n]+?)\*(?!\*)")  # *x* -> fpdf2's __x__ (bold ** stays)
STATUS_LABEL = {"draft": "DRAFT - not reviewed", "approved": "APPROVED", "rejected": "REJECTED", "published": "PUBLISHED"}


def clean(text: str | None) -> str:
    text = (text or "").translate(_PUNCT).encode("latin-1", "replace").decode("latin-1")
    return re.sub(r"(?<=\S) {2,}(?=\S)", " ", text)  # "year — a" must not become "year  -  a"


def inline_md(text: str) -> str:
    """Markdown inline -> fpdf2 markdown: links become their text, *italic* becomes __italic__."""
    text = _LINK.sub(r"\1", text)
    text = _ITALIC.sub(r"__\1__", text)
    return clean(text.replace("_ _", " "))


def blocks(body_md: str) -> list[tuple[str, str]]:
    """("img", its markdown line) pictures, ("h", text) headings, ("li", text) bullets, ("quote", text), ("p", text) paragraphs."""
    out: list[tuple[str, str]] = []
    para: list[str] = []

    def flush():
        if para:
            out.append(("p", " ".join(para)))
            para.clear()

    for raw in body_md.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            flush()
        elif body_images.LINE.match(line):
            flush()
            out.append(("img", line))
        elif m := re.match(r"^#{1,6}\s+(.*)", line):
            flush()
            out.append(("h", m.group(1)))
        elif m := re.match(r"^(?:[-*+]|\d+[.)])\s+(.*)", line):
            flush()
            out.append(("li", m.group(1)))
        elif line.startswith(">"):
            flush()
            out.append(("quote", line.lstrip("> ")))
        elif re.fullmatch(r"[-*_]{3,}", line):
            flush()
        else:
            para.append(line)
    flush()
    return out


def _image(url: str) -> bytes | None:
    try:
        check_url_allowed(url)
        with httpx.Client(timeout=15, follow_redirects=True) as http:
            r = http.get(url)
        if r.status_code != 200 or len(r.content) > MAX_IMAGE_BYTES:
            return None
        return r.content
    except Exception:  # noqa: BLE001 - a missing photo must not stop the export
        return None


class _Doc(FPDF):
    def __init__(self, footer_text: str):
        super().__init__(format="Letter")
        self.footer_text = footer_text
        self.set_margins(22, 20, 22)
        self.set_auto_page_break(True, margin=20)

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, self.footer_text, align="L")
        self.set_x(-40)
        self.cell(18, 5, f"Page {self.page_no()}/{{nb}}", align="R")


def _draw(pdf: FPDF, data: bytes, credit: str | None) -> None:
    """A picture across the page (at most MAX_IMAGE_HEIGHT tall) with its credit under it."""
    try:
        from PIL import Image

        w = pdf.epw
        with Image.open(io.BytesIO(data)) as im:
            ratio = im.height / im.width if im.width else 0.5
        h = min(w * ratio, MAX_IMAGE_HEIGHT)
        iw = h / ratio if ratio else w
        pdf.image(io.BytesIO(data), x=pdf.l_margin + (w - iw) / 2, w=iw, h=h)
        if credit:
            pdf.set_font("Helvetica", "", 7.5)
            pdf.set_text_color(*MUTED)
            pdf.multi_cell(w, 4, clean(credit), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(4)
    except Exception:  # noqa: BLE001 - unsupported image format: export without it
        pass


def article_pdf(a: GeneratedArticle, image_bytes: bytes | None = None, fetch_image: bool = True,
                load: Callable[[str], bytes | None] | None = None) -> bytes:
    """load: reads a picture's bytes from its address (None: download it)."""
    exported = datetime.now(timezone.utc).strftime("%b %d, %Y %H:%M UTC")
    status = STATUS_LABEL.get(a.status, a.status.upper())
    pdf = _Doc(clean(f"Potomac24 / NewsAI  -  {status}  -  article #{a.id}  -  exported {exported}"))
    pdf.alias_nb_pages()
    pdf.add_page()
    w = pdf.epw

    # Eyebrow: category, status, date
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*ACCENT)
    when = (a.updated_at or a.created_at)
    date = when.strftime("%B %d, %Y") if when else ""
    pdf.cell(w, 5, clean(f"{a.category.upper()}   |   {status}   |   {date}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    pdf.set_font("Times", "B", 24)
    pdf.set_text_color(*INK)
    pdf.multi_cell(w, 10, clean(a.headline), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if a.dek:
        pdf.ln(1)
        pdf.set_font("Times", "I", 13)
        pdf.set_text_color(*MUTED)
        pdf.multi_cell(w, 6.5, clean(a.dek), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    load = load or _image
    data = image_bytes if image_bytes is not None else (load(a.image_url) if a.image_url and fetch_image else None)
    if data:
        _draw(pdf, data, a.image_credit)

    for kind, text in blocks(a.body_md):
        pdf.set_text_color(*INK)
        if kind == "img":
            picture = body_images.parse(text) or {}
            if fetch_image and picture and (data := load(picture["url"])):
                pdf.ln(1.5)
                _draw(pdf, data, picture["caption"])
        elif kind == "h":
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 13)
            pdf.multi_cell(w, 7, inline_md(text).replace("__", "").replace("**", ""), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(1)
        elif kind == "li":
            pdf.set_font("Times", "", 12)
            pdf.cell(6, 6.2, "-")
            pdf.multi_cell(w - 6, 6.2, inline_md(text), markdown=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(1)
        elif kind == "quote":
            pdf.ln(1.5)
            pdf.set_font("Times", "I", 12)
            pdf.set_x(pdf.l_margin + 8)
            pdf.multi_cell(w - 8, 6.2, inline_md(text), markdown=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(2.5)
        else:
            pdf.set_font("Times", "", 12)
            pdf.multi_cell(w, 6.2, inline_md(text), markdown=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(2.5)

    if a.sources:
        pdf.ln(3)
        pdf.set_draw_color(*MUTED)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + w, pdf.get_y())
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*MUTED)
        pdf.cell(w, 5, "SOURCES", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        for s in a.sources:
            pdf.set_font("Helvetica", "", 8.5)
            pdf.set_text_color(*INK)
            label = clean(f"{s.source.name}: {s.title}")
            if s.url.startswith("internal://"):
                pdf.multi_cell(w, 4.6, label + " (submitted transcript)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            else:
                pdf.multi_cell(w, 4.6, label, link=s.url, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
                pdf.set_font("Helvetica", "", 7)
                pdf.set_text_color(*MUTED)
                pdf.multi_cell(w, 3.8, clean(s.url[:160]), link=s.url, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(1)

    return bytes(pdf.output())
