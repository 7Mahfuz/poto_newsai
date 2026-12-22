"""AI remake of an article photo: the editor describes a change ("make it a night scene", "remove the logo",
"turn it into a watercolor illustration") and a free image-editing model returns a new picture.

Uses Cloudflare Workers AI (free plan: 10,000 neurons a day per account, resets 00:00 UTC). With the default
model, FLUX.2 [klein] 4B, one 1024-px edit costs about 125 neurons, so roughly 80 edits a day. Slow is fine:
an edit usually takes 5-60 seconds.

Several accounts can be set (CLOUDFLARE_ACCOUNTS). They take turns; an account whose token is refused
(expired, revoked, wrong account id) rests for 6 hours and one whose daily limit is used up rests until
00:00 UTC, and the next account takes the edit at once.

A remake of an outlet's photo is still based on that photo: it keeps the original's credit and rights
caution (see editorial.IMAGE_RIGHTS).
"""

from __future__ import annotations

import base64
import io
import logging
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import httpx

from app.config import get_settings
from app.services.fetch.http import Blocked, check_url_allowed
from app.services.llm.keypool import KeyPool
from app.services.llm.router import RateLimited, call_with_keys

log = logging.getLogger(__name__)

MAX_SOURCE_BYTES = 15 * 1024 * 1024
INPUT_SIDE = 768  # the photo is shrunk to this before sending: enough detail, few neurons
OUTPUT_SIDE = 1024  # longest side of the new picture
TIMEOUT = 180  # seconds; editing models can be slow on the free plan
CF_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
REFUSED_REST = 6 * 3600  # a refused token rests this long (or until the keys change / the API restarts)


class ImageEditError(Exception):
    """Plain-language reason the remake failed (shown to the editor)."""


class AccountUnusable(ImageEditError):
    """This Cloudflare account can't take edits for a while: try the next one."""

    def __init__(self, message: str, kind: str, rest_seconds: float):
        super().__init__(message)
        self.kind = kind  # "refused" | "limit"
        self.rest_seconds = rest_seconds


def available() -> bool:
    return bool(get_settings().cloudflare_pairs)


_pool_lock = threading.Lock()
_pool_cache: tuple[tuple[str, ...], KeyPool] | None = None


def _pool() -> KeyPool:
    """One rotation pool per set of accounts (rebuilt when the accounts in the settings change)."""
    global _pool_cache
    keys = tuple(f"{a}:{t}" for a, t in get_settings().cloudflare_pairs)
    with _pool_lock:
        if _pool_cache is None or _pool_cache[0] != keys:
            _pool_cache = (keys, KeyPool(list(keys), rpm=30, max_wait=5))
        return _pool_cache[1]


def pool_status() -> list[dict]:
    """Per-account usage for the Settings page (labels only, never the ids or tokens)."""
    if not available():
        return []
    return [{**st, "key": f"acct#{i + 1}"} for i, st in enumerate(_pool().status())]


def _until_utc_midnight() -> float:
    now = datetime.now(timezone.utc)
    reset = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (reset - now).total_seconds() + 60


def download(url: str) -> bytes:
    """Fetch a photo from the web (public hosts only, redirects checked too)."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; NewsAI/0.1; image remake)", "Accept": "image/*"}
    with httpx.Client(timeout=30, follow_redirects=False, headers=headers) as http:
        for _ in range(4):
            try:
                check_url_allowed(url)
            except Blocked as e:
                raise ImageEditError("This picture's address can't be downloaded by the server.") from e
            try:
                with http.stream("GET", url) as r:
                    if r.is_redirect and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code >= 400:
                        raise ImageEditError(f"The photo's website refused to send it (HTTP {r.status_code}).")
                    data = bytearray()
                    for chunk in r.iter_bytes():
                        data += chunk
                        if len(data) > MAX_SOURCE_BYTES:
                            raise ImageEditError("The original photo is over 15 MB, too large to remake.")
                    return bytes(data)
            except httpx.HTTPError as e:
                raise ImageEditError(f"Couldn't download the original photo ({type(e).__name__}).") from e
    raise ImageEditError("The photo's address redirects too many times.")


def _fit(w: int, h: int, side: int) -> tuple[int, int]:
    """Scale (w, h) so the longest side is `side`, both multiples of 16 (what diffusion models expect)."""
    scale = side / max(w, h)
    return max(256, round(w * scale / 16) * 16), max(256, round(h * scale / 16) * 16)


def prepare(data: bytes) -> tuple[bytes, int, int]:
    """(PNG of the photo shrunk to INPUT_SIDE, output width, output height)."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError) as e:
        raise ImageEditError("The original isn't a picture the AI can read (JPEG, PNG, WebP or GIF).") from e
    out_w, out_h = _fit(*img.size, OUTPUT_SIDE)
    if max(img.size) > INPUT_SIDE:
        img = img.resize(_fit(*img.size, INPUT_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), out_w, out_h


PROMPT = (
    "Edit this news photo. {instruction}. Keep everything else as it is: realistic, natural light, {text_rule}."
)
NO_TEXT_EDIT = "no added text, captions, logos or watermarks"

MAX_TEXT = 60  # longer lettering comes out garbled: image models spell short phrases best


def clean_text(text: str | None) -> str:
    """The editor's words to letter onto a picture: one line, no quotes (they would break the prompt)."""
    return " ".join((text or "").replace('"', "").replace("\u201c", "").replace("\u201d", "").split())[:MAX_TEXT]


def _text_rule(text: str) -> str:
    """Prompt wording for lettering: the exact words, large and clean, and nothing else written anywhere."""
    return (
        f'with the text "{text}" written clearly in large, bold, clean sans-serif letters, spelled exactly as given, '
        "placed where it is easy to read and does not cover the main subject. No other text, captions, logos or "
        "watermarks"
    )


RECREATE_PROMPT = (
    "Re-create this news photo as a new, original editorial photograph of the same subject and setting{about}. "
    "Use a different camera angle, framing and lighting so it is clearly a new picture, while keeping what it "
    "shows. Realistic, natural light, documentary style. Remove all text, captions, logos and watermarks; no "
    "recognizable real faces."
)


def remake(data: bytes, instruction: str, text: str | None = None) -> tuple[bytes, str]:
    """Send the photo and the editor's instruction to the editing model. Returns (image bytes, content type).
    `text`: words to letter onto the picture; empty keeps it free of text."""
    text = clean_text(text)
    rule = _text_rule(text) if text else NO_TEXT_EDIT
    return _edit(data, PROMPT.format(instruction=instruction.strip().rstrip("."), text_rule=rule))


def recreate(data: bytes, description: str = "") -> tuple[bytes, str]:
    """A new picture made from the source photo (same subject, new shot), for a draft's automatic AI picture.
    `description` (what the story is about) steers it; the photo itself is the main guide."""
    description = " ".join((description or "").split()).strip().rstrip(".")
    about = f" ({description[:400]})" if description else ""
    return _edit(data, RECREATE_PROMPT.format(about=about))


def _edit(data: bytes, prompt: str) -> tuple[bytes, str]:
    """Send a photo and a prompt to the editing model.

    Tries the Cloudflare accounts in turn: a refused token or a used-up daily limit moves on to the next."""
    s = get_settings()
    if not available():
        raise ImageEditError(
            "AI image remake isn't set up. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, or several "
            "accounts in CLOUDFLARE_ACCOUNTS (free Cloudflare Workers AI), on the server."
        )
    png, width, height = prepare(data)
    pool = _pool()
    failures: list[AccountUnusable] = []

    def call(slot):
        account, _, token = slot.key.partition(":")
        try:
            r = httpx.post(
                CF_URL.format(account=account, model=s.image_edit_model),
                headers={"Authorization": f"Bearer {token}"},
                data={"prompt": prompt, "width": str(width), "height": str(height)},
                files={"input_image_0": ("photo.png", png, "image/png")},
                timeout=TIMEOUT,
            )
        except httpx.TimeoutException as e:
            raise ImageEditError("The AI took too long (over 3 minutes). Try again in a moment.") from e
        except httpx.HTTPError as e:
            raise ImageEditError(f"Couldn't reach Cloudflare Workers AI ({type(e).__name__}).") from e
        try:
            return _read_response(r)
        except AccountUnusable as e:
            log.info("Cloudflare %s unusable (%s), trying the next account", f"acct#{slot.index + 1}", e.kind)
            failures.append(e)
            raise

    try:
        return call_with_keys(pool, call, lambda e: isinstance(e, AccountUnusable))
    except RateLimited as e:
        raise ImageEditError(_all_resting_message(len(pool), failures)) from e


# One house style for every AI picture (IMAGE_HOUSE_STYLE): an illustration, never a fake news photo. The
# client found realistic "photos" of events that never happened fake (2026-12-19).
# No site or brand name in the prompt: the model letters any name it is given onto the picture.
GENERATE_PROMPT = (
    "Illustration for a regional business and innovation news story. Subject: {description}. "
    "Style: {style}. {design}{shape}. {text_rule}."
)
# How the picture is laid out and framed ("Design" under New AI picture, 2026-12-22). "plain" adds nothing.
DESIGNS = {
    "plain": "",
    "frame": "Framed design: the scene sits inside a clean, even white border with a thin coloured inner line, like a printed card",
    "poster": "Editorial poster design: bold layout with a strong focal point, large geometric shapes and layered colour blocks, "
              "a solid border around the whole picture",
    "rounded": "The scene sits in a rounded-corner panel with a soft shadow, centred on a plain solid background",
    "badge": "Circular badge design: the scene inside a bold round emblem with a double ring border, on a plain background",
    "collage": "Paper collage design: cut-paper layers with torn edges and visible paper texture, framed by a thin border",
    "duotone": "Duotone design in deep navy and cobalt blue with a red accent, high contrast, framed by a thin white border",
}
NO_TEXT_GEN = "No text, captions, logos, watermarks or recognizable real people"
SHAPES = {
    "wide": ("wide 16:9 composition", "1024", "576"),
    "square": ("square 1:1 composition", "1024", "1024"),
    # A magazine cover: tall, with calm space at the top and bottom where the title and cover lines sit.
    "portrait": ("tall portrait 3:4 composition with calm space at the top and bottom for magazine text", "768", "1024"),
}


def fit_shape(data: bytes, ctype: str, shape: str) -> tuple[bytes, str]:
    """Centre-crop a picture to the shape's aspect ratio. FLUX.1 [schnell] takes no size and always answers
    1024 x 1024, so a "wide" or "portrait" picture is only asked for in words; this makes the shape real."""
    from PIL import Image, UnidentifiedImageError

    _, w, h = SHAPES.get(shape, SHAPES["wide"])
    target = int(w) / int(h)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        return data, ctype
    ratio = img.width / img.height
    if abs(ratio - target) / target < 0.03:
        return data, ctype  # already the right shape
    if ratio > target:  # too wide: trim the sides
        new_w = round(img.height * target)
        left = (img.width - new_w) // 2
        box = (left, 0, left + new_w, img.height)
    else:  # too tall: trim top and bottom
        new_h = round(img.width / target)
        top = (img.height - new_h) // 2
        box = (0, top, img.width, top + new_h)
    buf = io.BytesIO()
    img.crop(box).convert("RGB").save(buf, "JPEG", quality=90, optimize=True)
    return buf.getvalue(), "image/jpeg"


def gen_model(text: str | None = None) -> str:
    """The Workers AI model `generate` uses. FLUX.2 models letter words well; with schnell as the picture model,
    lettering goes to the FLUX.2 editing model instead (schnell misspells)."""
    s = get_settings()
    if clean_text(text) and "flux-2" not in s.image_gen_model and "flux-2" in s.image_edit_model:
        return s.image_edit_model
    return s.image_gen_model


def generate(description: str, shape: str = "wide", text: str | None = None, design: str | None = None) -> tuple[bytes, str]:
    """A new picture from a text description (no photo to start from). Returns (image bytes, content type).
    `text`: words to letter onto the picture; empty keeps it free of text. `design`: a DESIGNS key (border,
    frame or layout); unknown or empty is "plain".

    Same accounts and rotation as `remake`. FLUX.1 [schnell] takes JSON; FLUX.2 models take a form. With
    lettering the FLUX.2 editing model draws it (when that is the edit model): schnell often misspells words."""
    s = get_settings()
    if not available():
        raise ImageEditError(
            "AI images aren't set up. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, or several "
            "accounts in CLOUDFLARE_ACCOUNTS (free Cloudflare Workers AI), on the server."
        )
    description = " ".join(description.split()).strip().rstrip(".")
    if not description:
        raise ImageEditError("Describe the picture first.")
    words, width, height = SHAPES.get(shape, SHAPES["wide"])
    text = clean_text(text)
    if text:
        rule = _text_rule(text)[0].upper() + _text_rule(text)[1:] + ". No recognizable real people"
    else:
        rule = NO_TEXT_GEN
    style = " ".join((getattr(s, "image_house_style", "") or "").split()).rstrip(".") or "Modern editorial illustration, not a photograph"
    framing = DESIGNS.get(design or "plain", "")
    prompt = GENERATE_PROMPT.format(description=description, style=style, design=f"{framing}. " if framing else "",
                                    shape=words[0].upper() + words[1:], text_rule=rule)[:2000]
    model = gen_model(text)
    pool = _pool()
    failures: list[AccountUnusable] = []

    def call(slot):
        account, _, token = slot.key.partition(":")
        url = CF_URL.format(account=account, model=model)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            if "flux-2" in model:
                # FLUX.2 only takes multipart/form-data: plain fields sent as form parts.
                form = {"prompt": (None, prompt), "width": (None, width), "height": (None, height)}
                r = httpx.post(url, headers=headers, files=form, timeout=TIMEOUT)
            else:
                r = httpx.post(url, headers=headers, json={"prompt": prompt, "steps": 6}, timeout=TIMEOUT)
        except httpx.TimeoutException as e:
            raise ImageEditError("The AI took too long (over 3 minutes). Try again in a moment.") from e
        except httpx.HTTPError as e:
            raise ImageEditError(f"Couldn't reach Cloudflare Workers AI ({type(e).__name__}).") from e
        try:
            return _read_response(r)
        except AccountUnusable as e:
            log.info("Cloudflare %s unusable (%s), trying the next account", f"acct#{slot.index + 1}", e.kind)
            failures.append(e)
            raise

    try:
        return call_with_keys(pool, call, lambda e: isinstance(e, AccountUnusable))
    except RateLimited as e:
        raise ImageEditError(_all_resting_message(len(pool), failures)) from e


def _all_resting_message(n: int, failures: list[AccountUnusable]) -> str:
    which = "The Cloudflare account" if n == 1 else f"All {n} Cloudflare accounts"
    kinds = {f.kind for f in failures}
    if kinds == {"refused"}:
        return (
            f"{which} refused the token{'s' if n > 1 else ''} (expired or revoked?). Make a new token (Workers AI "
            "Read + Edit) and update CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNTS on the server."
        )
    if kinds == {"limit"}:
        return f"{which} used up the free daily AI image limit. It resets at 00:00 UTC (7-8 pm Eastern)."
    return (
        f"{which} can't take edits right now (daily limit used up or token refused). The limit resets at "
        "00:00 UTC; see Settings > Key rotation."
    )


def _read_response(r: httpx.Response) -> tuple[bytes, str]:
    ctype = r.headers.get("content-type", "")
    if r.status_code < 400 and ctype.startswith("image/"):
        return r.content, ctype.split(";")[0]
    try:
        body = r.json()
    except ValueError:
        body = {}
    errors = " ".join(str(e.get("message", e)) for e in body.get("errors") or [] if e)
    low = errors.lower()
    if r.status_code in (401, 403) or "authentication" in low or "identifier is invalid" in low:
        raise AccountUnusable(
            "Cloudflare refused the token. Check CLOUDFLARE_API_TOKEN (needs Workers AI Read + Edit).",
            "refused",
            REFUSED_REST,
        )
    if r.status_code == 429 or "neuron" in low or "limit" in low:
        raise AccountUnusable(
            "The free daily AI image limit is used up. It resets at 00:00 UTC (7-8 pm Eastern).",
            "limit",
            _until_utc_midnight(),
        )
    if r.status_code >= 400 or not body.get("success", True):
        log.warning("Workers AI image edit failed: %s %s", r.status_code, errors or r.text[:300])
        raise ImageEditError(f"The AI couldn't remake the photo: {errors[:200] or f'HTTP {r.status_code}'}.")
    result = body.get("result") if isinstance(body.get("result"), dict) else body
    b64 = result.get("image") if isinstance(result, dict) else None
    if not b64:
        raise ImageEditError("The AI answered without a picture. Try a different instruction.")
    try:
        img = base64.b64decode(b64)
    except ValueError as e:
        raise ImageEditError("The AI sent back a picture that couldn't be read.") from e
    return img, "image/png" if img.startswith(b"\x89PNG") else "image/jpeg"
