"""Send an approved story to potomac24.com: the Potomac24 AI Posts plugin saves it as a draft under Posts > News AI Post.

The plugin's key can only add drafts, so nothing is published from here, and a story that is already there is never
overwritten. The plugin is in wordpress/potomac24-ai-posts.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from itertools import groupby
from urllib.parse import urlsplit

import httpx
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

from app.config import get_settings
from app.models import GeneratedArticle
from app.services import body_images

log = logging.getLogger(__name__)

MAX_SIDE = 1600  # pixels: wide enough for the site's full-width picture
MAX_PICTURES = 20  # as in the plugin

_md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


class SendError(Exception):
    """Readable reason a story wasn't sent."""


def configured() -> bool:
    s = get_settings()
    return bool(s.wordpress_ai_url.strip() and s.wordpress_ai_key.strip())


# --- Text: markdown to WordPress blocks, so editors can change it block by block -----------------------------------


def _block(name: str, html: str, attrs: dict | None = None) -> str:
    a = " " + json.dumps(attrs, separators=(",", ":")) if attrs else ""
    return f"<!-- wp:{name}{a} -->\n{html}\n<!-- /wp:{name} -->"


def _inline(node: SyntaxTreeNode) -> str:
    """The words of a paragraph, heading or list item, with their links and emphasis."""
    out = []
    for child in node.children:
        if child.type == "inline":
            tokens = [t for t in child.token.children or [] if t.type != "image"]
            out.append(_md.renderer.renderInline(tokens, _md.options, {}).strip())
    return "".join(out)


def _render(node: SyntaxTreeNode) -> str:
    if node.type == "paragraph":
        text = _inline(node)
        return _block("paragraph", f"<p>{text}</p>") if text else ""
    if node.type == "heading":
        level = min(max(int(node.tag[1]), 2), 6)  # the headline is the page's only h1
        return _block("heading", f'<h{level} class="wp-block-heading">{_inline(node)}</h{level}>',
                      {"level": level} if level != 2 else None)
    if node.type in ("bullet_list", "ordered_list"):
        tag = "ol" if node.type == "ordered_list" else "ul"
        items = "\n\n".join(_list_item(i) for i in node.children)
        return _block("list", f'<{tag} class="wp-block-list">{items}</{tag}>', {"ordered": True} if tag == "ol" else None)
    if node.type == "blockquote":
        inner = "\n\n".join(filter(None, map(_render, node.children)))
        return _block("quote", f'<blockquote class="wp-block-quote">{inner}</blockquote>')
    if node.type == "hr":
        return _block("separator", '<hr class="wp-block-separator has-alpha-channel-opacity"/>')
    if node.type == "table":
        return _block("table", f'<figure class="wp-block-table">{_plain(node)}</figure>')
    return _block("html", _plain(node))


def _plain(node: SyntaxTreeNode) -> str:
    return _md.renderer.render(node.to_tokens(), _md.options, {}).strip()


def _list_item(item: SyntaxTreeNode) -> str:
    parts = [_render(c) if c.type in ("bullet_list", "ordered_list") else _inline(c) for c in item.children]
    return _block("list-item", f"<li>{'<br>'.join(p for p in parts if p and not p.startswith('<!--'))}"
                               f"{''.join(p for p in parts if p.startswith('<!--'))}</li>")


def to_blocks(text: str) -> str:
    return "\n\n".join(filter(None, (_render(n) for n in SyntaxTreeNode(_md.parse(text)).children)))


# --- Pictures --------------------------------------------------------------------------------------------------------


def _jpeg(data: bytes) -> bytes:
    """A web-sized JPEG, whatever came in (WordPress refuses some formats, and phone photos are huge)."""
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        page = Image.new("RGB", img.size, "white")
        page.paste(img, mask=img.getchannel("A"))
        img = page
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88, optimize=True)
    return buf.getvalue()


def payload(a: GeneratedArticle, load: Callable[[str], bytes]) -> tuple[dict, list[str]]:
    """(what the plugin receives, what had to be left out). load: a picture's bytes from its address."""
    pictures: list[dict] = []
    left_out: list[str] = []

    def add(url: str, alt: str, caption: str, main: bool) -> int | None:
        what = "The main picture" if main else f"A picture in the story ({alt or caption or 'no description'})"
        if len(pictures) >= MAX_PICTURES:
            left_out.append(f"{what} was left out: at most {MAX_PICTURES} pictures can be sent.")
            return None
        try:
            data = _jpeg(load(url))
        except Exception as e:  # noqa: BLE001 - a picture that can't be read must not stop the story
            log.info("Picture %s of story %s not sent: %s", url, a.id, e)
            left_out.append(f"{what} couldn't be loaded. Add it in WordPress.")
            return None
        pictures.append({"data": base64.b64encode(data).decode(), "alt": alt, "caption": caption, "main": main})
        return len(pictures) - 1

    if a.image_url:
        add(a.image_url, a.headline, a.image_credit or "", True)
    texts, placed = body_images.split(a.body_md)
    parts: list[str] = []
    done = 0
    for before, group in groupby(placed, key=lambda x: x[0]):
        parts.append(to_blocks("\n\n".join(texts[done:before])))
        done = before
        marks = []
        for _, line in group:
            p = body_images.parse(line)
            i = add(p["url"], p["alt"], p["caption"], False)
            if i is not None:
                marks.append(f"[[p24-picture-{i}]]")
        if len(marks) > 1:  # pictures next to each other: side by side, as on the Review page
            parts.append(_block("gallery", '<figure class="wp-block-gallery has-nested-images columns-2 is-cropped">'
                                + "\n\n".join(marks) + "</figure>", {"columns": 2, "linkTo": "none"}))
        else:
            parts += marks
    parts.append(to_blocks("\n\n".join(texts[done:])))
    return {
        "newsai_id": a.id,
        "title": a.headline,
        "content": "\n\n".join(filter(None, parts)),
        "excerpt": a.dek or "",
        "categories": a.p24_categories or [],
        "tags": [t for t in a.tags or [] if isinstance(t, str)],
        "pictures": pictures,
    }, left_out


# --- Sending ---------------------------------------------------------------------------------------------------------


def send(a: GeneratedArticle, load: Callable[[str], bytes]) -> dict:
    """Send the story and note on it where it went. Returns {"created": False when it was already there, "warnings"}."""
    if not configured():
        raise SendError("WordPress isn't connected yet. An admin has to add WORDPRESS_AI_KEY on the server.")
    s = get_settings()
    base = s.wordpress_ai_url.strip().rstrip("/")
    u = urlsplit(base)
    if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
        raise SendError("WORDPRESS_AI_URL must start with https, or the key could be read on the way.")
    body, warnings = payload(a, load)
    try:
        r = httpx.post(f"{base}/drafts", json=body, headers={"X-NewsAI-Key": s.wordpress_ai_key.strip(), "User-Agent": s.http_user_agent},
                       timeout=httpx.Timeout(120, connect=20))
    except httpx.TimeoutException as e:
        raise SendError("WordPress took too long to answer. The story may have arrived: press the button again to check. "
                        "It is never added twice.") from e
    except httpx.HTTPError as e:
        raise SendError("WordPress couldn't be reached. Try again in a moment.") from e
    try:
        d = r.json()
    except ValueError:
        d = None
    if not r.is_success or not isinstance(d, dict) or not d.get("post_id"):
        raise SendError(_refusal(r, d if isinstance(d, dict) else {}))
    a.wordpress = {"post_id": int(d["post_id"]), "edit_url": str(d.get("edit_url") or ""),
                   "sent_at": datetime.now(timezone.utc).isoformat() if d.get("created") or not a.wordpress else a.wordpress["sent_at"]}
    return {"created": bool(d.get("created")), "warnings": warnings + [str(w) for w in d.get("warnings") or []]}


def _refusal(r: httpx.Response, d: dict) -> str:
    code = str(d.get("code") or "")
    log.warning("WordPress refused a story (%s %s): %s", r.status_code, code, r.text[:300])
    if code in ("p24_ai_wrong_key", "p24_ai_no_key"):
        return "WordPress refused the key. Make a new one in WordPress (Settings > NewsAI connection) and save it on the server."
    if code == "rest_no_route":
        return "The Potomac24 AI Posts plugin on the website is missing, switched off or too old."
    if code.startswith("p24_ai_") and d.get("message"):
        return str(d["message"])
    if r.status_code in (401, 403, 406, 429, 503):
        return f"The website's firewall blocked NewsAI (HTTP {r.status_code}). Allow this server in Wordfence or at the web host."
    if r.status_code == 413:
        return "The story's pictures are too large for the website. Remove some and send it again."
    return f"WordPress didn't save the story (HTTP {r.status_code})."
