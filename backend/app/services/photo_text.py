"""Put the editor's words on a picture: a headline band (exact text, drawn by the server, no AI) and, optionally, the
photo's credit in a corner. Instant and free.

Licences: a picture whose licence forbids changed versions (CC BY-ND) is refused. A changed CC picture must say it
was changed, so the new credit ends with "text added"; a CC BY-SA one stays under CC BY-SA.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.models import Upload
from app.services import images

WIDTH = 1200  # every result is this wide: text stays sharp on small portraits too
MAX_LINES = 3
FONTS_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",  # the server (fonts-dejavu-core in the Dockerfile)
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "DejaVuSans-Bold.ttf",
)
FONTS_REGULAR = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "DejaVuSans.ttf",
)


class PhotoTextError(Exception):
    """The text can't be put on this picture; the message says why, for the editor."""


def _font(paths: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(f"{lines[-1]} {word}", font=font) <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def render(data: bytes, text: str, position: str = "bottom", credit: str | None = None) -> bytes:
    """The picture with `text` in a dark band at the `position` ("top" or "bottom") and `credit` small in a
    corner. Returns a JPEG."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise PhotoTextError("That picture couldn't be opened. Pick another one.") from e
    img = img.convert("RGB")
    h = round(img.height * WIDTH / img.width)
    img = img.resize((WIDTH, h), Image.LANCZOS)
    text = " ".join(text.split())
    margin = round(WIDTH * 0.045)

    # The biggest size (down to a floor) that fits the text in MAX_LINES lines.
    draw = ImageDraw.Draw(img)
    for size in range(round(WIDTH * 0.06), round(WIDTH * 0.028) - 1, -2):
        font = _font(FONTS_BOLD, size)
        lines = _wrap(draw, text, font, WIDTH - 2 * margin)
        if len(lines) <= MAX_LINES:
            break
    else:
        raise PhotoTextError("That text is too long for the picture. Shorten it to a few words.")
    line_h = round(size * 1.22)
    band_h = len(lines) * line_h + 2 * margin * 2 // 3

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    top = 0 if position == "top" else h - band_h
    # A soft fade into the band so it doesn't look pasted on.
    fade = round(band_h * 0.6)
    for i in range(fade):
        a = round(170 * (i + 1) / fade)
        y = (top + band_h + fade - 1 - i) if position == "top" else (top - fade + i)
        od.line([(0, y), (WIDTH, y)], fill=(0, 0, 0, a))
    od.rectangle([0, top, WIDTH, top + band_h], fill=(0, 0, 0, 175))
    y = top + margin * 2 // 3
    for line in lines:
        od.text((margin, y), line, font=font, fill=(255, 255, 255, 255))
        y += line_h

    if credit:
        cfont = _font(FONTS_REGULAR, max(14, round(WIDTH * 0.016)))
        label = credit if len(credit) <= 90 else credit[:87] + "…"
        pad, box_h = 8, round(cfont.size * 1.45)
        x0 = round(WIDTH - od.textlength(label, font=cfont) - 2 * pad - 10)
        y0 = (h - box_h - 10) if position == "top" else 10  # the corner away from the band
        od.rectangle([x0, y0, WIDTH - 10, y0 + box_h], fill=(0, 0, 0, 140))
        od.text((x0 + pad, y0 + box_h // 2), label, font=cfont, fill=(255, 255, 255, 230), anchor="lm")

    out = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=85, optimize=True, progressive=True)
    return buf.getvalue()


def _base_credit(orig: dict) -> str:
    """The original photo's credit, without an earlier "text added"."""
    return (orig.get("original_credit") if orig.get("text_added") else None) or orig.get("credit") or "Unknown"


def credit_for(orig: dict) -> str:
    """The credit printed on the picture: the original photo's, with the licence when it isn't already in it."""
    credit = _base_credit(orig)
    lic = orig.get("license") or ""
    # Commons, Openverse and Congress credits already end with their licence in brackets.
    if lic and orig.get("safe") and "(" not in credit and not orig.get("ai_generated"):
        credit = f"{credit} ({lic})"
    return credit


def base_picture(orig: dict) -> str:
    """The picture to draw on: new text replaces earlier text instead of stacking on it."""
    return (orig.get("text_base") if orig.get("text_added") else None) or orig["url"]


def check_allowed(orig: dict) -> None:
    if images.no_derivatives(orig.get("license")):
        raise PhotoTextError(
            f"This picture's licence ({orig['license']}) doesn't allow changed versions, so text can't be added. "
            "Use it as it is, or pick another picture."
        )


def text_candidate(db: Session, orig: dict, data: bytes, text: str, base_url: str | None = None) -> dict:
    """Store the picture with text with the uploads and return it as an image candidate. It keeps the original's
    licence, person and rights status (an outlet's photo with text still needs rights confirmed)."""
    from app.services.daily_desk import upload_url  # daily_desk imports a lot; keep this module light

    up = Upload(id=uuid.uuid4().hex, filename="photo-with-text.jpg", content_type="image/jpeg", size=len(data), data=data)
    db.add(up)
    db.flush()
    url = upload_url(up.id, base_url)
    keep = {k: orig[k] for k in ("outlet", "link", "license", "person", "person_about", "rights_confirmed",
                                 "rights_confirmed_by", "ai_generated", "ai_edited", "instruction", "based_on")
            if orig.get(k)}
    base = _base_credit(orig)
    return {
        **keep,
        "url": url,
        "thumb": url,
        "credit": f"{base} · text added"[:300],
        "original_credit": base,
        "provider": "text",
        "safe": bool(orig.get("safe")),
        "text_added": text,
        "text_base": base_picture(orig),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
