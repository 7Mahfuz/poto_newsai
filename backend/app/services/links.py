"""The links in a source, for the editor and the reader: the ways to take part, and every link in the article.

Stored on each source (`raw_articles.links`) as [{"url", "text", "kind", "in"?}], kind:
- "apply"       a way to apply, submit, enter or nominate (funding, pitch competitions)
- "register"    a way to register, RSVP or buy tickets (events)
- "donate"      a way to donate, give or sponsor
- "volunteer"   a way to volunteer
- "participate" a survey, poll, vote, petition or call for public comment
- "source"      the program's or event's own page (drafts written from a Funding / Pitch / Events card)
- "link"        any other link in the article's text

Only links in the article itself count as "link" (not the site's menus and footers). Action links are also
taken from the rest of the page, since the button is often outside the article text ("in": "page"), but never
from its menus, page header or footer, and donate / volunteer / take-part links not from its sidebars either
(that is where a site asks support for itself). Social media posts have no link texts: the words around each
address in the post say what it is for.

Every draft ends with a "How to get involved" box listing the action links of its sources (`with_action_box`).
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlparse

import trafilatura

from app.services.fetch.http import is_public_http_url

MAX_LINKS = 40
# Sharing buttons, logins and the like: not something the story points to.
_NOISE = re.compile(
    r"(facebook\.com/sharer|twitter\.com/intent|x\.com/intent|linkedin\.com/share|linkedin\.com/sharing|"
    r"pinterest\.com/pin|reddit\.com/submit|wa\.me/|api\.whatsapp\.com|addtoany\.com|/wp-login|/feed/?$|"
    r"/privacy|/terms|/cookie|/login|/log-in|/signin|/sign-in|/my-account|/account/|action=register|/wp-admin|"
    r"/newsletters?(?:[/?#]|$)|/subscribe(?:[/?#]|$))",
    re.I,
)
# A site's own chrome: logging in, its newsletter, support for the outlet itself.
_NOISE_TEXT = re.compile(
    r"newsletter|subscribe|\blog ?in\b|\bsign ?in\b|my account|create (?:an |your )?account|journalism|newsroom|"
    r"become a member|\bmembership\b",
    re.I,
)
_REGISTER = re.compile(
    r"\b(register|registration|rsvp|tickets?|sign ?up|save (?:my|your|a) (?:seat|spot)|reserve (?:a|my|your) (?:seat|spot))\b",
    re.I,
)
_REGISTER_URL = re.compile(r"[/=._-](register|registration|rsvp|tickets?)\b|eventbrite\.|lu\.ma/|luma\.com|meetup\.com", re.I)
# The address's word is a whole path part ("/donate", "/donate.html"), not part of a story's slug ("/donated-to-x").
_END = r"(?=[/?#]|$|\.(?:html?|php|aspx?)\b)"
_DONATE = re.compile(
    r"\bdonate\b|\bmake an? (?:gift|donation)\b|\bgive (?:now|today|online|here|back)\b|\bdonation (?:page|form)\b|"
    r"\bbecome an? sponsor\b|\bsponsor(?:ship)? (?:opportunities|packages|form|now)\b|\bcontribute (?:now|today|here|online)\b",
    re.I,
)
_DONATE_URL = re.compile(
    rf"[/=._-](donate|donation|donations|give|giving|sponsorship|sponsor-us|support-us){_END}|gofundme\.com|givebutter\.com|"
    r"donorbox\.org|classy\.org|givelively\.org|networkforgood\.|every\.org/|paypal\.com/donate|zeffy\.com|idonate\.com",
    re.I,
)
_VOLUNTEER = re.compile(r"\bvolunteer(?:ing)?\b(?! fire)|\bvolunteers needed\b", re.I)
_VOLUNTEER_URL = re.compile(
    rf"[/=._-](volunteer|volunteering|volunteers){_END}|volunteermatch\.org|signupgenius\.com|signup\.com/", re.I
)
_PARTICIPATE = re.compile(
    r"\btake (?:the|our|a|this) (?:survey|poll|quiz)\b|\b(?:complete|fill out|answer) (?:the|our|a|this) (?:survey|questionnaire)\b|"
    r"\bsign (?:the|our|this) petition\b|\bcast (?:your|a) (?:vote|ballot)\b|\bvote (?:now|here|today|for)\b|"
    r"\b(?:submit|share|give|leave) (?:us )?(?:your |a |an )?(?:public )?(?:comments?|feedback|input|thoughts|views)\b|"
    r"\btake part\b",
    re.I,
)
_PARTICIPATE_URL = re.compile(
    rf"[/=._-](survey|petition|vote|poll|feedback|public-comments?){_END}|surveymonkey\.com|qualtrics\.com|change\.org/p/|"
    r"actionnetwork\.org|formstack\.com",
    re.I,
)

# The ways a reader can take part, in the order the "How to get involved" box lists them.
ACTION_KINDS = ("apply", "register", "donate", "volunteer", "participate")
ACTION_LABEL = {"apply": "Apply", "register": "Register", "donate": "Donate", "volunteer": "Volunteer", "participate": "Take part"}


def _same_site(url: str, page_url: str | None) -> bool:
    return bool(page_url) and (urlparse(url).hostname or "").lower() == (urlparse(page_url).hostname or "").lower()


def action_kind(url: str, text: str | None, page_url: str | None = None) -> str | None:
    """apply | register | donate | volunteer | participate, from the link's words (or, when they say nothing,
    its address); None when it is none of them.

    With `page_url`, a link within that same site is judged by its path only: on eventbrite.com every link
    contains "eventbrite.", but only the ones leaving a page for Eventbrite are a way to buy tickets."""
    from app.services.opportunities import APPLY_TEXT, APPLY_URL

    text = text or ""
    if _same_site(url, page_url):
        p = urlparse(url)
        url = p.path + (f"?{p.query}" if p.query else "")
    # The words first: "Sign up to volunteer" is a volunteer link, "Submit feedback" a call for comment.
    for kind, rx in (("volunteer", _VOLUNTEER), ("donate", _DONATE), ("participate", _PARTICIPATE),
                     ("register", _REGISTER), ("apply", APPLY_TEXT)):
        if rx.search(text):
            return kind
    for kind, rx in (("register", _REGISTER_URL), ("apply", APPLY_URL), ("donate", _DONATE_URL),
                     ("volunteer", _VOLUNTEER_URL), ("participate", _PARTICIPATE_URL)):
        if rx.search(url or ""):
            return kind
    return None


def link_kind(url: str, text: str | None, page_url: str | None = None) -> str:
    """One of ACTION_KINDS, or "link"."""
    return action_kind(url, text, page_url) or "link"


def _usable(url: str, page_url: str, text: str = "") -> bool:
    if not url or _NOISE.search(url) or _NOISE_TEXT.search(text or "") or not is_public_http_url(url):
        return False
    a, b = urlparse(url), urlparse(page_url)
    return not (a.netloc == b.netloc and a.path.rstrip("/") == b.path.rstrip("/"))  # the page itself / its anchors


def body_links(html: str, url: str) -> list[tuple[str, str]]:
    """(text, absolute url) for every link in the article's main text."""
    try:
        doc = trafilatura.bare_extraction(html, url=url, include_links=True, include_comments=False, favor_precision=True)
    except Exception:  # noqa: BLE001 - a page trafilatura can't parse just has no body links
        return []
    body = getattr(doc, "body", None) if doc is not None else None
    if body is None:
        return []
    out = []
    for ref in body.iter("ref"):
        target = (ref.get("target") or "").strip()
        if target and not target.startswith(("#", "mailto:", "tel:", "javascript:")):
            out.append((" ".join("".join(ref.itertext()).split())[:160], urljoin(url, target)))
    return out


class _PageLinks(HTMLParser):
    """Every link on a page as (text, href, region): region is "chrome" inside the site's menus, footer or page
    header (a header inside <main> / <article> is the content's own), "aside" in a sidebar, else "content"."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str, str]] = []
        self._chrome = 0
        self._aside = 0
        self._content = 0
        self._headers: list[bool] = []  # per open <header>: is it the site's chrome?
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "footer"):
            self._chrome += 1
        elif tag == "header":
            chrome = self._content == 0
            self._headers.append(chrome)
            self._chrome += chrome
        elif tag == "aside":
            self._aside += 1
        elif tag in ("main", "article"):
            self._content += 1
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_endtag(self, tag):
        if tag in ("nav", "footer"):
            self._chrome = max(0, self._chrome - 1)
        elif tag == "header" and self._headers:
            self._chrome = max(0, self._chrome - self._headers.pop())
        elif tag == "aside":
            self._aside = max(0, self._aside - 1)
        elif tag in ("main", "article"):
            self._content = max(0, self._content - 1)
        elif tag == "a" and self._href is not None:
            region = "chrome" if self._chrome else "aside" if self._aside else "content"
            self.links.append((" ".join("".join(self._text).split())[:160], self._href, region))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)


def page_action_links(html: str, url: str, limit: int = 15) -> list[tuple[str, str, str]]:
    """(text, absolute url, kind) for the action links anywhere on the page outside its chrome."""
    parser = _PageLinks()
    try:
        parser.feed(html[:1_500_000])
    except Exception:  # noqa: BLE001 - broken HTML still yields the links read so far
        pass
    out: list[tuple[str, str, str]] = []
    for text, href, region in parser.links:
        href = (href or "").strip()
        if region == "chrome" or not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(url, href)
        kind = action_kind(absolute, text, url)
        if kind is None or (region == "aside" and kind not in ("apply", "register")):
            continue
        out.append((text, absolute, kind))
        if len(out) >= limit:
            break
    return out


def _key(url: str) -> str:
    return url.split("#", 1)[0].rstrip("/")


def page_links(html: str, url: str) -> list[dict]:
    """Action links first, then the article's other links; each address once."""
    seen: set[str] = set()
    action: list[dict] = []
    other: list[dict] = []
    for text, href in body_links(html, url):
        if _key(href) in seen or not _usable(href, url, text):
            continue
        seen.add(_key(href))
        kind = link_kind(href, text, url)
        (action if kind != "link" else other).append({"url": href[:1500], "text": (text or "")[:160], "kind": kind})
    for text, href, kind in page_action_links(html, url, limit=12):
        if _key(href) in seen or not _usable(href, url, text):
            continue
        seen.add(_key(href))
        action.append({"url": href[:1500], "text": (text or "")[:160], "kind": kind, "in": "page"})
    return (action + other)[:MAX_LINKS]


_POST_URL = re.compile(r"https?://[^\s<>\"'()\[\]{}]+", re.I)


def text_links(text: str, urls: list[str]) -> list[dict]:
    """The links of a social media post (no link texts there): each address's kind from the words just before
    and after it in the post ("Register here 👉 https://..."), else from the address itself."""
    text = text or ""
    out: list[dict] = []
    seen: set[str] = set()
    for url in urls:
        if not url or _key(url) in seen or _NOISE.search(url):
            continue
        seen.add(_key(url))
        at = text.find(url)
        if at < 0:
            context = ""
        else:
            before = text[max(0, at - 120):at].split("\n\n")[-1]  # this paragraph only
            before = _POST_URL.sub(" ", before)  # not the words of the address before it
            after = text[at + len(url):at + len(url) + 60].split("\n", 1)[0]
            context = f"{before} {after}"
        out.append({"url": url[:1500], "text": "", "kind": link_kind(url, context)})
    return out[:MAX_LINKS]


def action_links(links: list[dict] | None) -> list[dict]:
    """The action links in a list (the source page's own link not included)."""
    return [x for x in links or [] if x.get("kind") in ACTION_KINDS]


# ---- The "How to get involved" box at the end of a draft -----------------------------------------------------
BOX_TITLE = "How to get involved"
MAX_BOX_LINKS = 6
MAX_BOX_PER_KIND = 4
# More buttons of one kind than this outside a page's article, and the page is a listing (an events calendar,
# a home page): which one is this story's can't be told, so none of them goes in the box.
MAX_PAGE_PER_KIND = 2
_BOX = re.compile(r"(?:^|\n)[ \t]*> \*\*" + re.escape(BOX_TITLE) + r"\*\*[^\n]*(?:\n[ \t]*>[^\n]*)*\n?")
# Words that say only what the box's label already says: "Apply now", "Click here to register".
_GENERIC = re.compile(
    r"\b(click|here|now|today|online|learn|read|more|info|information|details|apply|application|register|registration|"
    r"rsvp|tickets?|get|buy|sign|up|donate|give|volunteer|vote|survey|take|part|the|a|an|to|for|this|our|your|link|"
    r"page|form|website|visit|go)\b",
    re.I,
)
# Words in a source's text that make an action link found outside its article plausible for this story.
_MENTIONS = {
    "apply": re.compile(r"\b(appl(?:y|ication|icants?)|nominat\w*|submissions?|deadline)\b", re.I),
    "register": re.compile(r"\b(regist\w*|rsvp|tickets?|sign ?up|attend\w*)\b", re.I),
    "donate": re.compile(r"\b(donat\w*|fundrais\w*|sponsor\w*|gifts?|contribut\w*)\b", re.I),
    "volunteer": re.compile(r"\bvolunteer\w*\b", re.I),
    "participate": re.compile(r"\b(survey|poll|vote|voting|petition|feedback|public comments?|input)\b", re.I),
}


def _short_url(url: str) -> str:
    p = urlparse(url)
    shown = (p.hostname or "").removeprefix("www.") + p.path.rstrip("/")
    return shown if len(shown) <= 48 else shown[:47] + "…"


def box_text(link: dict) -> str:
    """What the link is called in the box: its own words when they say more than the label, else its address."""
    text = " ".join((link.get("text") or "").split())
    if text and len(_GENERIC.sub(" ", text).split()) >= 2 and len(text) <= 90:
        return text
    return _short_url(link["url"])


def story_action_links(sources) -> list[dict]:
    """The action links for a draft's box, from its sources (objects with .links and .text): those in the
    article itself or a post, and those found elsewhere on the page when the source's text speaks of that
    action and the page isn't a listing of many. Each address once, at most MAX_BOX_PER_KIND of a kind, in
    ACTION_KINDS order."""
    seen: set[str] = set()
    picked: list[dict] = []
    for s in sources:
        text = getattr(s, "text", None) or ""
        found = action_links(getattr(s, "links", None))
        on_page: dict[str, int] = {}
        for x in found:
            if x.get("in") == "page":
                on_page[x["kind"]] = on_page.get(x["kind"], 0) + 1
        for x in found:
            if _key(x["url"]) in seen:
                continue
            if x.get("in") == "page" and (on_page[x["kind"]] > MAX_PAGE_PER_KIND or not _MENTIONS[x["kind"]].search(text)):
                continue
            seen.add(_key(x["url"]))
            picked.append(x)
    picked.sort(key=lambda x: ACTION_KINDS.index(x["kind"]))
    out: list[dict] = []
    for x in picked:
        if sum(1 for y in out if y["kind"] == x["kind"]) < MAX_BOX_PER_KIND:
            out.append(x)
    return out[:MAX_BOX_LINKS]


def _md_url(url: str) -> str:
    return quote(url, safe=":/?#@!$&'*+,;=%~-._")  # spaces, brackets and parentheses would break a markdown link


def action_box(links: list[dict]) -> str:
    """The highlighted box (a markdown block quote): a title, then one line per link."""
    if not links:
        return ""
    lines = [f"> **{BOX_TITLE}**"]
    for x in links:
        label = ACTION_LABEL.get(x["kind"], "Link")
        text = box_text(x).replace("[", "(").replace("]", ")")
        lines.append(f"> - **{label}:** [{text}]({_md_url(x['url'])})")
    return "\n".join(lines)


def strip_action_box(body_md: str | None) -> str:
    return _BOX.sub("\n", body_md or "").rstrip()


def split_action_box(body_md: str | None) -> tuple[str, str]:
    """(the body without its box, the box as it stands, edits included; "" when there is none)."""
    m = _BOX.search(body_md or "")
    return strip_action_box(body_md), (m.group(0).strip() if m else "")


def has_action_box(body_md: str | None) -> bool:
    return bool(_BOX.search(body_md or ""))


def with_action_box(body_md: str, links: list[dict]) -> str:
    """The body ending with a fresh box of these links (an old box replaced; none when there are no links)."""
    body = strip_action_box(body_md)
    box = action_box(links)
    return f"{body}\n\n{box}" if box else body
