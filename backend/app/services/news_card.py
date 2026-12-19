"""The Potomac24 news card: a story's picture made without AI.

The headline on Potomac24's own design (charcoal with the brand's blue and red, the potomac24 wordmark), with
the story's label (Funding, Events, ...) and the organization's logo when one is known. Every press-release story
gets the same clean look instead of an unrelated stock photo or an AI drawing. Drawn by the server in a moment.
"""

from __future__ import annotations

import io
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, UnidentifiedImageError

from app.services.photo_text import FONTS_BOLD, FONTS_REGULAR, _font

log = logging.getLogger(__name__)

W, H = 1200, 675  # 16:9, the size news sites and social cards use
MARGIN = 72
CHARCOAL = (25, 28, 32)  # #191c20, potomac24.com's dark
CHARCOAL_2 = (34, 39, 46)
BLUE = (51, 102, 204)  # #3366cc, the brand mark's blue
RED = (254, 0, 0)  # #fe0000, the brand mark's red
MUTED = (201, 206, 214)
WORDMARK = Path(__file__).resolve().parent.parent / "data" / "potomac24-logo-white.png"
LOGO_BOX = 112
MAX_LINES = 4


class CardError(Exception):
    pass


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(f"{lines[-1]} {word}", font=font) <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def _fit_headline(draw: ImageDraw.ImageDraw, text: str, width: int, height: int):
    """The biggest bold size (72 down to 38) at which the headline fits in MAX_LINES lines and the height."""
    for size in range(72, 37, -2):
        font = _font(FONTS_BOLD, size)
        lines = _wrap(draw, text, font, width)
        line_h = round(size * 1.18)
        if len(lines) <= MAX_LINES and len(lines) * line_h <= height:
            return font, lines, line_h
    font = _font(FONTS_BOLD, 38)
    lines = _wrap(draw, text, font, width)[:MAX_LINES]
    lines[-1] = lines[-1].rstrip(".,;:") + "…"
    return font, lines, round(38 * 1.18)


def _logo_tile(data: bytes) -> Image.Image | None:
    """The organization's logo inside a white rounded tile; None when the bytes aren't a usable picture."""
    try:
        logo = Image.open(io.BytesIO(data))
        logo.load()
    except (UnidentifiedImageError, OSError):
        return None
    if logo.width < 32 or logo.height < 32:  # a 16px favicon blown up looks worse than no logo
        return None
    logo = logo.convert("RGBA")
    tile = Image.new("RGBA", (LOGO_BOX, LOGO_BOX), (0, 0, 0, 0))
    mask = Image.new("L", (LOGO_BOX, LOGO_BOX), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, LOGO_BOX - 1, LOGO_BOX - 1), radius=18, fill=255)
    tile.paste(Image.new("RGBA", (LOGO_BOX, LOGO_BOX), (255, 255, 255, 255)), (0, 0), mask)
    inner = LOGO_BOX - 20
    logo.thumbnail((inner, inner), Image.LANCZOS)
    tile.alpha_composite(logo, ((LOGO_BOX - logo.width) // 2, (LOGO_BOX - logo.height) // 2))
    return tile


def render(headline: str, label: str | None = None, org_name: str | None = None, logo: bytes | None = None) -> bytes:
    """The card as a JPEG (1200 x 675)."""
    headline = " ".join((headline or "").split())
    if not headline:
        raise CardError("The story has no headline to put on the card yet.")
    img = Image.new("RGB", (W, H), CHARCOAL)
    draw = ImageDraw.Draw(img)
    # A quiet diagonal light from the top right, so the card isn't a flat slab.
    for i in range(0, W + H, 6):
        t = max(0.0, 1 - i / (W + H) * 1.6)
        col = tuple(round(CHARCOAL[k] + (CHARCOAL_2[k] - CHARCOAL[k]) * t) for k in range(3))
        draw.line([(W - i, 0), (W, i)], fill=col, width=6)

    # Top: the potomac24 wordmark, and the story's label in a blue pill on the right.
    top = 56
    try:
        mark = Image.open(WORDMARK).convert("RGBA")
        mark.thumbnail((250, 62), Image.LANCZOS)
        img.paste(mark, (MARGIN, top), mark)
        mark_h = mark.height
    except OSError:
        draw.text((MARGIN, top), "potomac24", font=_font(FONTS_BOLD, 40), fill=(255, 255, 255))
        mark_h = 48
    if label:
        lfont = _font(FONTS_BOLD, 22)
        text = re.sub(r"\s+", " ", label).strip().upper()[:40]
        tw = draw.textlength(text, font=lfont)
        x1 = W - MARGIN
        x0 = x1 - tw - 36
        y0 = top + (mark_h - 44) // 2
        draw.rounded_rectangle((x0, y0, x1, y0 + 44), radius=22, fill=BLUE)
        draw.text((x0 + 18, y0 + 22), text, font=lfont, fill=(255, 255, 255), anchor="lm")

    # Footer: the organization's logo and name.
    foot_y = H - MARGIN - LOGO_BOX - 6
    tile = _logo_tile(logo) if logo else None
    name_x = MARGIN
    if tile is not None:
        img.paste(tile, (MARGIN, foot_y), tile)
        name_x = MARGIN + LOGO_BOX + 24
    if org_name:
        nfont = _font(FONTS_REGULAR, 32)
        name = org_name.strip()
        while draw.textlength(name, font=nfont) > W - name_x - MARGIN and len(name) > 8:
            name = name.rstrip("…")[:-1].rstrip() + "…"
        if tile is None:
            draw.rectangle((MARGIN, foot_y + LOGO_BOX // 2 - 14, MARGIN + 8, foot_y + LOGO_BOX // 2 + 14), fill=RED)
            name_x = MARGIN + 24
        draw.text((name_x, foot_y + LOGO_BOX // 2), name, font=nfont, fill=MUTED, anchor="lm")

    # The headline fills the space between.
    head_top = top + mark_h + 52
    head_bottom = foot_y - 40 if (tile is not None or org_name) else H - MARGIN - 20
    font, lines, line_h = _fit_headline(draw, headline, W - 2 * MARGIN, head_bottom - head_top)
    y = head_top + max(0, (head_bottom - head_top - len(lines) * line_h) // 2)
    draw.rectangle((MARGIN, y + 6, MARGIN + 6, y + len(lines) * line_h - 10), fill=RED)
    for line in lines:
        draw.text((MARGIN + 30, y), line, font=font, fill=(255, 255, 255))
        y += line_h

    # The brand's two colours along the bottom edge.
    draw.rectangle((0, H - 12, round(W * 0.7), H), fill=BLUE)
    draw.rectangle((round(W * 0.7), H - 12, W, H), fill=RED)

    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, optimize=True, progressive=True)
    return buf.getvalue()


def candidate(db, headline: str, label: str | None = None, org_name: str | None = None,
              logo_url: str | None = None, base_url: str | None = None) -> dict:
    """Draw the card, keep it with the uploads and return it as an image candidate. A logo that can't be
    downloaded is left out (the card still has the organization's name)."""
    from app.models import Upload
    from app.services import daily_desk, image_edit

    logo = None
    if logo_url:
        try:
            logo = daily_desk.photo_bytes(db, logo_url)
        except (image_edit.ImageEditError, Exception) as e:  # noqa: BLE001 - the card is fine without the logo
            log.info("News card: logo %s not downloaded (%s)", logo_url, e)
    data = render(headline, label, org_name, logo)
    up = Upload(id=uuid.uuid4().hex, filename="potomac24-card.jpg", content_type="image/jpeg", size=len(data), data=data)
    db.add(up)
    db.flush()
    url = daily_desk.upload_url(up.id, base_url)
    return {
        "url": url,
        "thumb": url,
        "credit": "Potomac24",
        "provider": "card",
        "license": "Potomac24 news card: free to use",
        "safe": True,
        "card": {"headline": headline[:300], "label": label, "org_name": org_name, "logo_url": logo_url},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def drop_uploads(db, cards: list[dict]) -> None:
    """Delete replaced cards' stored pictures (a card is redrawn whenever the headline or logo changes)."""
    from app.models import Upload
    from app.services.daily_desk import _UPLOAD_URL

    for c in cards:
        m = _UPLOAD_URL.search(c.get("url") or "")
        up = db.get(Upload, m.group(1)) if m else None
        if up is not None:
            db.delete(up)
