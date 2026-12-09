"""Magazine covers: five built-in HTML designs, the editor's own HTML (typed, uploaded or written by AI from a
prompt) and an uploaded image used as the whole cover.

Every design is a small HTML template with {{placeholders}}, so a built-in design can be copied, edited and
handed back as a custom one without losing the live title, date, photos and headlines. The template's root is
`<div class="cv cv-NAME">` and its CSS is scoped under `.cv-NAME`; the page wraps it in a 210 × 297 mm
`<section class="cover">`.
"""

from __future__ import annotations

import base64
import html as htmlmod
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from bs4 import BeautifulSoup, Comment

if TYPE_CHECKING:  # pragma: no cover
    from app.services.magazine import Issue

DATA = Path(__file__).resolve().parent.parent / "data"
MAX_COVER_HTML = 30_000
MAX_LINES = 4

SANS = "'Helvetica Neue', Arial, 'Liberation Sans', 'DejaVu Sans', sans-serif"
SERIF = "Georgia, 'Liberation Serif', 'DejaVu Serif', 'Times New Roman', serif"

# Shown where a story photo is missing, so no design needs an "if there is a photo" branch.
NO_PHOTO = "data:image/svg+xml;base64," + base64.b64encode(
    b'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="600" viewBox="0 0 800 600">'
    b'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16407a"/>'
    b'<stop offset="1" stop-color="#0a2346"/></linearGradient></defs><rect width="800" height="600" fill="url(#g)"/>'
    b'<text x="760" y="560" text-anchor="end" font-family="Arial" font-weight="700" font-size="220" '
    b'fill="#ffffff" fill-opacity="0.07">24</text></svg>'
).decode()


@lru_cache
def logo_uri(variant: str = "color") -> str:
    """The Potomac24 logo as a data: URI ("color" for light backgrounds, "white" for dark ones)."""
    name = "potomac24-logo-white.png" if variant == "white" else "potomac24-logo.png"
    return "data:image/png;base64," + base64.b64encode((DATA / name).read_bytes()).decode()


@lru_cache
def logo_bytes(variant: str = "color") -> bytes:
    return (DATA / ("potomac24-logo-white.png" if variant == "white" else "potomac24-logo.png")).read_bytes()


# ---------------------------------------------------------------------------------------------------------------
# Built-in designs

CLASSIC = f"""<style>
.cv-classic {{ background: #f6f2ea; color: #0d2f5f; font-family: {SERIF}; }}
.cv-classic .bar {{ position: absolute; top: 12mm; left: 14mm; right: 14mm; height: 17mm; border-bottom: 0.7mm solid #0d2f5f; }}
.cv-classic .logo {{ position: absolute; left: 0; top: 0; height: 13mm; }}
.cv-classic .issue {{ position: absolute; right: 0; top: 2mm; text-align: right; font: 700 8pt {SANS}; letter-spacing: .22em; text-transform: uppercase; }}
.cv-classic .issue span {{ display: block; margin-top: 1.5mm; font-weight: 400; letter-spacing: .12em; color: #5d6b80; }}
.cv-classic .photo {{ position: absolute; top: 35mm; left: 14mm; right: 14mm; height: 138mm; background: #0d2f5f center / cover no-repeat; }}
.cv-classic .tag {{ position: absolute; left: 0; bottom: 0; background: var(--cover-accent, #e52521); color: #fff; font: 700 8.5pt {SANS}; letter-spacing: .2em; text-transform: uppercase; padding: 2.5mm 5mm; }}
.cv-classic .text {{ position: absolute; top: 180mm; left: 14mm; right: 14mm; bottom: 22mm; overflow: hidden; }}
.cv-classic h1 {{ margin: 0; font-size: 42pt; line-height: 1.02; font-weight: 700; color: #0d2f5f; }}
.cv-classic .sub {{ margin: 3mm 0 0; font-size: 14pt; line-height: 1.3; color: #4a5568; font-style: italic; }}
.cv-classic .sub:empty {{ display: none; }}
.cv-classic .cover-lines {{ list-style: none; margin: 6mm 0 0; padding: 4mm 0 0; border-top: 0.3mm solid #c9c1b3; column-count: 2; column-gap: 8mm; }}
.cv-classic .cover-lines li {{ break-inside: avoid; margin: 0 0 3mm; font-size: 10.5pt; line-height: 1.25; color: #1f2937; }}
.cv-classic .cover-lines b {{ display: block; font: 700 7pt {SANS}; letter-spacing: .2em; text-transform: uppercase; color: var(--cover-accent, #e52521); margin-bottom: .8mm; }}
.cv-classic .foot {{ position: absolute; left: 0; right: 0; bottom: 0; height: 13mm; background: #0d2f5f; color: #fff; font: 700 7.5pt {SANS}; letter-spacing: .25em; text-transform: uppercase; }}
.cv-classic .foot span {{ position: absolute; top: 5mm; }}
.cv-classic .foot .l {{ left: 14mm; }}
.cv-classic .foot .r {{ right: 14mm; font-weight: 400; color: #c7d2e3; }}
</style>
<div class="cv cv-classic">
  <div class="bar">
    <img class="logo" src="{{{{logo}}}}" alt="Potomac24">
    <div class="issue">{{{{month}}}}<span>{{{{count}}}}</span></div>
  </div>
  <div class="photo" style="background-image: url('{{{{photo}}}}')"><div class="tag">{{{{kicker}}}}</div></div>
  <div class="text">
    <h1>{{{{title}}}}</h1>
    <p class="sub">{{{{subtitle}}}}</p>
    {{{{headlines}}}}
  </div>
  <div class="foot"><span class="l">potomac24.com</span><span class="r">Community · Impact · Entrepreneurship</span></div>
</div>"""

BOLD = f"""<style>
.cv-bold {{ background: #0b1020 center / cover no-repeat; color: #fff; font-family: {SERIF}; }}
.cv-bold .shade {{ position: absolute; top: 0; left: 0; right: 0; bottom: 0;
  background: linear-gradient(180deg, rgba(4,10,26,.78) 0%, rgba(4,10,26,.15) 32%, rgba(4,10,26,.25) 55%, rgba(4,10,26,.94) 100%); }}
.cv-bold .logo {{ position: absolute; top: 14mm; left: 14mm; height: 12mm; }}
.cv-bold .date {{ position: absolute; top: 17mm; right: 14mm; font: 700 8pt {SANS}; letter-spacing: .25em; text-transform: uppercase; }}
.cv-bold .cover-lines {{ position: absolute; top: 40mm; left: 14mm; width: 74mm; list-style: none; margin: 0; padding: 0; }}
.cv-bold .cover-lines li {{ border-left: 1.2mm solid var(--cover-accent, #e52521); padding: .5mm 0 .5mm 3.5mm; margin: 0 0 5mm; font-size: 11pt; line-height: 1.25; font-weight: 700; }}
.cv-bold .cover-lines b {{ display: block; font: 700 6.8pt {SANS}; letter-spacing: .22em; text-transform: uppercase; color: #ffd2c9; margin-bottom: .8mm; }}
.cv-bold .bottom {{ position: absolute; left: 14mm; right: 14mm; bottom: 16mm; }}
.cv-bold .tag {{ display: inline-block; background: var(--cover-accent, #e52521); color: #fff; font: 700 8.5pt {SANS}; letter-spacing: .22em; text-transform: uppercase; padding: 2.2mm 4.5mm; }}
.cv-bold h1 {{ margin: 5mm 0 0; font-size: 54pt; line-height: .98; font-weight: 700; }}
.cv-bold .sub {{ margin: 4mm 0 0; font-size: 15pt; line-height: 1.3; color: #e6e9f0; max-width: 150mm; }}
.cv-bold .sub:empty {{ display: none; }}
.cv-bold .count {{ margin-top: 5mm; font: 400 8pt {SANS}; letter-spacing: .2em; text-transform: uppercase; color: #b8c1d4; }}
</style>
<div class="cv cv-bold" style="background-image: url('{{{{photo}}}}')">
  <div class="shade"></div>
  <img class="logo" src="{{{{logo_white}}}}" alt="Potomac24">
  <div class="date">{{{{date}}}}</div>
  {{{{headlines}}}}
  <div class="bottom">
    <div class="tag">{{{{kicker}}}}</div>
    <h1>{{{{title}}}}</h1>
    <p class="sub">{{{{subtitle}}}}</p>
    <div class="count">{{{{count}}}} · potomac24.com</div>
  </div>
</div>"""

MINIMAL = f"""<style>
.cv-minimal {{ background: #ffffff; color: #111111; font-family: {SERIF}; }}
.cv-minimal .logo {{ position: absolute; top: 14mm; left: 14mm; height: 10mm; }}
.cv-minimal .no {{ position: absolute; top: 16mm; right: 14mm; font: 400 8.5pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: #555; }}
.cv-minimal .rule {{ position: absolute; top: 31mm; left: 14mm; right: 14mm; border-top: 0.25mm solid #111; }}
.cv-minimal .head {{ position: absolute; top: 40mm; left: 14mm; right: 14mm; height: 92mm; overflow: hidden; }}
.cv-minimal .tag {{ font: 700 8pt {SANS}; letter-spacing: .3em; text-transform: uppercase; color: var(--cover-accent, #e52521); }}
.cv-minimal h1 {{ margin: 4mm 0 0; font-size: 50pt; line-height: 1; font-weight: 400; letter-spacing: -.01em; }}
.cv-minimal .sub {{ margin: 5mm 0 0; font-size: 13pt; line-height: 1.35; font-style: italic; color: #444; max-width: 140mm; }}
.cv-minimal .sub:empty {{ display: none; }}
.cv-minimal .photo {{ position: absolute; right: 14mm; bottom: 30mm; width: 96mm; height: 128mm; background: #ddd center / cover no-repeat; }}
.cv-minimal .lines {{ position: absolute; left: 14mm; bottom: 30mm; width: 78mm; }}
.cv-minimal .lines h2 {{ margin: 0 0 4mm; font: 700 7.5pt {SANS}; letter-spacing: .3em; text-transform: uppercase; color: #111; }}
.cv-minimal .cover-lines {{ list-style: none; margin: 0; padding: 0; counter-reset: n; }}
.cv-minimal .cover-lines li {{ counter-increment: n; border-top: 0.25mm solid #d4d4d4; padding: 3mm 0 3mm 10mm; position: relative; font-size: 11pt; line-height: 1.25; }}
.cv-minimal .cover-lines li::before {{ content: counter(n, decimal-leading-zero); position: absolute; left: 0; top: 3.3mm; font: 700 8pt {SANS}; color: var(--cover-accent, #e52521); }}
.cv-minimal .cover-lines b {{ display: block; font: 400 6.8pt {SANS}; letter-spacing: .2em; text-transform: uppercase; color: #777; margin-bottom: .8mm; }}
.cv-minimal .foot {{ position: absolute; left: 14mm; right: 14mm; bottom: 14mm; border-top: 0.25mm solid #111; padding-top: 3mm; font: 400 7.5pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: #555; }}
.cv-minimal .foot span {{ float: right; }}
</style>
<div class="cv cv-minimal">
  <img class="logo" src="{{{{logo}}}}" alt="Potomac24">
  <div class="no">{{{{month}}}}</div>
  <div class="rule"></div>
  <div class="head">
    <div class="tag">{{{{kicker}}}}</div>
    <h1>{{{{title}}}}</h1>
    <p class="sub">{{{{subtitle}}}}</p>
  </div>
  <div class="lines"><h2>In this issue</h2>{{{{headlines}}}}</div>
  <div class="photo" style="background-image: url('{{{{photo}}}}')"></div>
  <div class="foot">potomac24.com<span>{{{{count}}}}</span></div>
</div>"""

MOSAIC = f"""<style>
.cv-mosaic {{ background: #0d2f5f; color: #fff; font-family: {SERIF}; }}
.cv-mosaic .logo {{ position: absolute; top: 13mm; left: 14mm; height: 11mm; }}
.cv-mosaic .date {{ position: absolute; top: 16mm; right: 14mm; font: 700 8pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: #c7d2e3; }}
.cv-mosaic .head {{ position: absolute; top: 34mm; left: 14mm; right: 14mm; height: 72mm; overflow: hidden; }}
.cv-mosaic .tag {{ font: 700 8pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: var(--cover-accent, #ff5a4f); }}
.cv-mosaic h1 {{ margin: 3mm 0 0; font-size: 40pt; line-height: 1.02; }}
.cv-mosaic .sub {{ margin: 3mm 0 0; font-size: 13pt; line-height: 1.3; color: #dbe3f0; }}
.cv-mosaic .sub:empty {{ display: none; }}
.cv-mosaic .tile {{ position: absolute; width: 88mm; height: 78mm; background: #16407a center / cover no-repeat; overflow: hidden; }}
.cv-mosaic .t1 {{ top: 110mm; left: 14mm; }} .cv-mosaic .t2 {{ top: 110mm; right: 14mm; }}
.cv-mosaic .t3 {{ top: 192mm; left: 14mm; }} .cv-mosaic .t4 {{ top: 192mm; right: 14mm; }}
.cv-mosaic .cap {{ position: absolute; left: 0; right: 0; bottom: 0; padding: 10mm 4mm 3.5mm; background: linear-gradient(180deg, rgba(5,15,35,0), rgba(5,15,35,.9)); font-size: 10.5pt; line-height: 1.2; font-weight: 700; }}
.cv-mosaic .cap b {{ display: block; font: 700 6.5pt {SANS}; letter-spacing: .2em; text-transform: uppercase; color: #ffd2c9; margin-bottom: .8mm; }}
.cv-mosaic .cap b:empty {{ display: none; }}
.cv-mosaic .foot {{ position: absolute; left: 14mm; right: 14mm; bottom: 10mm; font: 400 7.5pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: #c7d2e3; }}
.cv-mosaic .foot span {{ float: right; }}
</style>
<div class="cv cv-mosaic">
  <img class="logo" src="{{{{logo_white}}}}" alt="Potomac24">
  <div class="date">{{{{date}}}}</div>
  <div class="head">
    <div class="tag">{{{{kicker}}}}</div>
    <h1>{{{{title}}}}</h1>
    <p class="sub">{{{{subtitle}}}}</p>
  </div>
  <div class="tile t1" style="background-image: url('{{{{photo1}}}}')"><div class="cap"><b>{{{{section1}}}}</b>{{{{headline1}}}}</div></div>
  <div class="tile t2" style="background-image: url('{{{{photo2}}}}')"><div class="cap"><b>{{{{section2}}}}</b>{{{{headline2}}}}</div></div>
  <div class="tile t3" style="background-image: url('{{{{photo3}}}}')"><div class="cap"><b>{{{{section3}}}}</b>{{{{headline3}}}}</div></div>
  <div class="tile t4" style="background-image: url('{{{{photo4}}}}')"><div class="cap"><b>{{{{section4}}}}</b>{{{{headline4}}}}</div></div>
  <div class="foot">potomac24.com<span>{{{{count}}}}</span></div>
</div>"""

SPLIT = f"""<style>
.cv-split {{ background: #ffffff; color: #fff; font-family: {SERIF}; }}
.cv-split .panel {{ position: absolute; top: 0; left: 0; bottom: 0; width: 92mm; background: var(--cover-accent, #0d2f5f); }}
.cv-split .edge {{ position: absolute; top: 0; bottom: 0; left: 92mm; width: 2.5mm; background: #e52521; }}
.cv-split .photo {{ position: absolute; top: 0; right: 0; bottom: 0; left: 94.5mm; background: #16407a center / cover no-repeat; }}
.cv-split .logo {{ position: absolute; top: 14mm; left: 12mm; height: 10.5mm; }}
.cv-split .head {{ position: absolute; top: 42mm; left: 12mm; width: 70mm; height: 140mm; overflow: hidden; }}
.cv-split .tag {{ font: 700 7.5pt {SANS}; letter-spacing: .25em; text-transform: uppercase; color: #ffd2c9; }}
.cv-split h1 {{ margin: 4mm 0 0; font-size: 30pt; line-height: 1.03; }}
.cv-split .sub {{ margin: 4mm 0 0; font-size: 12pt; line-height: 1.35; color: #dbe3f0; }}
.cv-split .sub:empty {{ display: none; }}
.cv-split .cover-lines {{ position: absolute; left: 12mm; width: 70mm; bottom: 30mm; list-style: none; margin: 0; padding: 0; }}
.cv-split .cover-lines li {{ border-top: 0.25mm solid rgba(255,255,255,.35); padding: 2.5mm 0; font-size: 10pt; line-height: 1.22; }}
.cv-split .cover-lines b {{ display: block; font: 700 6.5pt {SANS}; letter-spacing: .2em; text-transform: uppercase; color: #ffd2c9; margin-bottom: .6mm; }}
.cv-split .foot {{ position: absolute; left: 12mm; width: 70mm; bottom: 13mm; font: 400 7pt {SANS}; letter-spacing: .22em; text-transform: uppercase; color: #c7d2e3; }}
</style>
<div class="cv cv-split">
  <div class="panel"></div>
  <div class="edge"></div>
  <div class="photo" style="background-image: url('{{{{photo}}}}')"></div>
  <img class="logo" src="{{{{logo_white}}}}" alt="Potomac24">
  <div class="head">
    <div class="tag">{{{{kicker}}}}</div>
    <h1>{{{{title}}}}</h1>
    <p class="sub">{{{{subtitle}}}}</p>
  </div>
  {{{{headlines}}}}
  <div class="foot">{{{{date}}}} · {{{{count}}}}</div>
</div>"""


@dataclass(frozen=True)
class Design:
    id: str
    name: str
    description: str
    source: str


DESIGNS: dict[str, Design] = {
    d.id: d
    for d in (
        Design("classic", "Potomac24 Classic", "Logo top left, big photo, headline and cover lines on warm paper.", CLASSIC),
        Design("bold", "Full-bleed photo", "The photo fills the page; white headline over a dark fade.", BOLD),
        Design("minimal", "Editorial minimal", "White page, large serif headline, numbered contents.", MINIMAL),
        Design("mosaic", "Story mosaic", "Navy cover with four story photos and their headlines.", MOSAIC),
        Design("split", "Split panel", "Colour panel with the headline on the left, photo on the right.", SPLIT),
    )
}
DEFAULT_DESIGN = "classic"

PLACEHOLDERS: dict[str, str] = {
    "logo": "Potomac24 logo for light backgrounds (image URL)",
    "logo_white": "Potomac24 logo for dark backgrounds (image URL)",
    "title": "Issue title",
    "subtitle": "Subtitle (may be empty)",
    "kicker": "Cover label, e.g. 'Special edition' (defaults to the month)",
    "date": "Issue date, e.g. December 7, 2026",
    "month": "Month and year, e.g. December 2026",
    "count": "Number of stories, e.g. 12 stories",
    "photo": "Cover photo (image URL)",
    "headlines": "Ready-made list of up to 4 cover lines: <ul class=\"cover-lines\"><li><b>Section</b>Headline</li>…</ul>",
    "photo1": "Photo of story 1 (also photo2…photo4)",
    "headline1": "Headline of story 1 (also headline2…headline4)",
    "section1": "Section of story 1 (also section2…section4)",
    "color": "Accent colour chosen in the editor, e.g. #e52521",
}

def photo_description(issue: Issue) -> str:
    """What an AI cover photo should show when the editor didn't say: the issue's theme from its title and
    lead stories (the editor sees this and can change it before trying again)."""
    o = issue.options
    leads = "; ".join(_clip(a.title, 90) for a in issue.articles[:3])
    theme = f"the theme of a magazine issue titled “{o.title}”" if o.title else "a regional innovation magazine"
    return _clip(f"A striking cover photo that captures {theme}, for entrepreneurs and innovators in Maryland, "
                 f"Virginia and Washington, D.C. Lead stories: {leads}", 560)


_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_0-9]+)\s*\}\}")


def _e(s: str | None) -> str:
    return htmlmod.escape(s or "", quote=True)


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"


def values(issue: Issue) -> dict[str, str]:
    """Placeholder values for this issue, already HTML-escaped (headlines is ready-made markup)."""
    from app.services.magazine import long_date

    o = issue.options
    d = issue.issue_date
    n = len(issue.articles)
    photo = issue.cover_image or NO_PHOTO
    lines = issue.articles[:MAX_LINES] if o.cover_lines else []
    v = {
        "logo": logo_uri("color"),
        "logo_white": logo_uri("white"),
        "title": _e(o.title),
        "subtitle": _e(o.subtitle),
        "kicker": _e(o.cover_kicker.strip() or f"{d:%B} {d.year}"),
        "date": _e(long_date(d)),
        "month": _e(f"{d:%B} {d.year}"),
        "count": f"{n} {'story' if n == 1 else 'stories'}",
        "photo": _e(photo),
        "color": _e(o.cover_color or "#e52521"),
        "headlines": (
            '<ul class="cover-lines">'
            + "".join(f"<li><b>{_e(a.section)}</b>{_e(_clip(a.title, 90))}</li>" for a in lines)
            + "</ul>"
        )
        if lines
        else "",
    }
    # Tiles: the stories in order, falling back to the cover photo so no tile is ever blank.
    with_photo = [a for a in issue.articles if a.image]
    for i in range(1, MAX_LINES + 1):
        a = issue.articles[i - 1] if i <= n else None
        v[f"photo{i}"] = _e((a.image if a and a.image else None) or (with_photo[(i - 1) % len(with_photo)].image if with_photo else photo))
        v[f"headline{i}"] = _e(_clip(a.title, 80)) if a else ""
        v[f"section{i}"] = _e(a.section) if a else ""
    return v


def fill(template: str, vals: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: vals.get(m.group(1), ""), template)


# ---------------------------------------------------------------------------------------------------------------
# The editor's own HTML: typed, uploaded as a file or written by AI. It ends up in a downloadable web page, so
# anything that can run code or load other pages is removed.

_DROP = [
    "script", "iframe", "frame", "frameset", "object", "embed", "applet", "form", "input", "button", "select",
    "textarea", "link", "meta", "base", "noscript", "template", "audio", "video", "title", "portal",
]
_BAD_URL = re.compile(r"^\s*(javascript|vbscript|data:text/html|data:application)", re.I)
_BAD_CSS = re.compile(r"@import[^;]*;?|expression\s*\(|javascript:|behavior\s*:|-moz-binding", re.I)


class CoverHtmlError(ValueError):
    """The cover HTML can't be used (empty after clean-up, or too long)."""


def sanitize(source: str) -> str:
    """The cover markup without scripts, event handlers, frames or remote stylesheets. A whole HTML document is
    reduced to its <style> blocks and <body> content."""
    if len(source) > MAX_COVER_HTML * 2:
        raise CoverHtmlError(f"The cover HTML is too long ({len(source):,} characters; {MAX_COVER_HTML:,} at most).")
    soup = BeautifulSoup(source or "", "html.parser")
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for t in soup.find_all(_DROP):
        t.decompose()
    styles = [s for s in soup.find_all("style")]
    for s in styles:
        s.string = _BAD_CSS.sub("", s.get_text())
    for t in soup.find_all(True):
        for attr in list(t.attrs):
            val = t.attrs[attr]
            sval = " ".join(val) if isinstance(val, list) else str(val)
            if attr.lower().startswith("on") or attr.lower() in ("srcdoc", "formaction"):
                del t.attrs[attr]
            elif attr.lower() in ("href", "src", "xlink:href", "action", "poster", "srcset") and _BAD_URL.match(sval):
                del t.attrs[attr]
            elif attr.lower() == "style":
                t.attrs[attr] = _BAD_CSS.sub("", sval)
    body = soup.find("body")
    if body is not None:
        head_styles = "".join(str(s) for s in styles if body not in s.parents)
        out = head_styles + body.decode_contents()
    else:
        for t in soup.find_all(["html", "head"]):
            t.unwrap()
        out = str(soup)
    out = out.strip()
    if len(out) > MAX_COVER_HTML:
        raise CoverHtmlError(f"The cover HTML is too long ({len(out):,} characters; {MAX_COVER_HTML:,} at most).")
    if not out:
        raise CoverHtmlError("The cover HTML is empty once scripts and frames are removed.")
    return out


def remote_images(markup: str) -> list[str]:
    """http(s) images a custom cover uses (so PDF and Word exports can download them)."""
    urls = re.findall(r"""<img[^>]+src\s*=\s*["']?(https?://[^"'\s>]+)""", markup, re.I)
    urls += re.findall(r"""url\(\s*["']?(https?://[^"')\s]+)""", markup, re.I)
    return [htmlmod.unescape(u) for u in urls]


# ---------------------------------------------------------------------------------------------------------------
# Rendering


def cover_section(issue: Issue, *, style: str | None = None, custom_html: str | None = None) -> str:
    """The cover <section> for the issue (or for another design, for the gallery thumbnails)."""
    o = issue.options
    style = style or o.cover_style
    accent = f' style="--cover-accent: {_e(o.cover_color)}"' if o.cover_color else ""
    if style == "upload" and issue.cover_upload_url:
        return (
            f'<section class="cover cover-upload"><img src="{_e(issue.cover_upload_url)}" '
            f'alt="{_e(o.title)} cover"></section>'
        )
    if style == "custom":
        markup = custom_html if custom_html is not None else o.cover_html
        if markup.strip():
            try:
                return f'<section class="cover cover-custom"{accent}>{fill(sanitize(markup), values(issue))}</section>'
            except CoverHtmlError:
                pass  # fall back to the default design rather than failing the whole issue
    design = DESIGNS.get(style) or DESIGNS[DEFAULT_DESIGN]
    return f'<section class="cover cover-{design.id}"{accent}>{fill(design.source, values(issue))}</section>'


def design_source(issue: Issue) -> str:
    """The HTML template the editor is currently using (the starting point for edits and AI changes)."""
    o = issue.options
    if o.cover_style == "custom" and o.cover_html.strip():
        return o.cover_html
    return (DESIGNS.get(o.cover_style) or DESIGNS[DEFAULT_DESIGN]).source


# ---------------------------------------------------------------------------------------------------------------
# AI: "describe the change" -> new cover HTML

AI_SYSTEM = f"""You are the art director of Potomac24, a community news site for the Washington DC region (logo: navy
"potomac" with a red "24"; brand colours navy #0d2f5f and red #e52521). You edit magazine cover designs written in
HTML and CSS.

You receive the current cover template and the editor's request. Return ONLY a JSON object:
{{"html": "<the complete new template>", "summary": "one or two sentences on what you changed",
  "fields": {{"title": "...", "subtitle": "...", "kicker": "...", "color": "#rrggbb"}}}}

Rules for "html":
- The page is A4 portrait, 210mm wide and 297mm high, rendered by a browser AND by WeasyPrint (a PDF engine).
  Use mm/pt units, absolute positioning or simple block/flex layout. No CSS grid, no JavaScript, no web fonts,
  no @import, no external stylesheets. Fonts: Georgia (serif) or Helvetica/Arial (sans-serif).
- The root element must be <div class="cv cv-mine"> and every CSS selector must start with .cv-mine so the cover
  never changes the rest of the magazine. Put the CSS in one <style> block before the root div.
- Keep the content live with these placeholders (write them literally, with double braces) instead of typing
  the text or URLs yourself:
{chr(10).join(f"  {{{{{k}}}}}: {v}" for k, v in PLACEHOLDERS.items())}
  Use images as <img src="{{{{logo}}}}"> or style="background-image: url('{{{{photo}}}}')" (inline style
  attribute, never inside the <style> block).
- Keep the Potomac24 logo visible, near the top left unless the editor asks otherwise. Keep text readable over
  photos (add a dark fade or a solid panel). Keep every element inside the page.
- Keep what the editor did not ask to change.

Rules for "fields": include a key only when the editor asks to change that text or the accent colour; otherwise
return an empty object. "color" must be a #rrggbb hex colour."""


def ai_user_prompt(issue: Issue, instruction: str) -> str:
    o = issue.options
    heads = "\n".join(f"- [{a.section}] {a.title}" for a in issue.articles[:MAX_LINES])
    return (
        f"EDITOR'S REQUEST:\n{instruction.strip()}\n\n"
        f"CURRENT TEXT (for context; keep using the placeholders):\n"
        f"title: {o.title}\nsubtitle: {o.subtitle or '(none)'}\nkicker: {o.cover_kicker or '(month)'}\n"
        f"accent colour: {o.cover_color or 'default'}\nlead stories:\n{heads}\n\n"
        f"CURRENT TEMPLATE:\n{design_source(issue)}"
    )


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def redesign(issue: Issue, instruction: str) -> dict:
    """Ask the LLM for a new cover template. Returns {html, summary, fields}; raises LLMError / CoverHtmlError."""
    from app.services.llm.router import get_router

    data, model = get_router().complete_json("cover_design", AI_SYSTEM, ai_user_prompt(issue, instruction))
    raw = data.get("html")
    if not isinstance(raw, str) or "<" not in raw:
        raise CoverHtmlError("The AI didn't return a cover design. Try describing the change differently.")
    html = sanitize(raw)
    fields_in = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    fields: dict[str, str] = {}
    limits = {"title": 120, "subtitle": 200, "kicker": 60}
    for key, limit in limits.items():
        val = fields_in.get(key)
        if isinstance(val, str) and val.strip():
            fields[key] = val.strip()[:limit]
    color = fields_in.get("color")
    if isinstance(color, str) and _HEX.match(color.strip()):
        fields["color"] = color.strip().lower()
    summary = data.get("summary") if isinstance(data.get("summary"), str) else ""
    return {"html": html, "summary": summary.strip()[:500] or "Cover updated.", "fields": fields, "model": model}
