"""Social posts: the chosen days' (today by default) LinkedIn and Facebook posts from the Potomac24 list, read through Apify on demand.

An editor presses "Get social posts" on the Review queue. Then:

1. Apify store actors read the list's LinkedIn and Facebook pages, asking only for posts published on the
   chosen days (Eastern time), so only those posts are paid for. One run per platform; `maxTotalChargeUsd` caps its cost.
2. Each post's links are collected. Links LinkedIn shortened (lnkd.in) are opened to find the real address when the
   post is written, although LinkedIn's robots.txt forbids programs that (owner's choice, 2026-12-21: the report or
   page a post shares holds the story's facts). Facebook's actor already returns the real addresses. The linked
   pages and PDF reports are read; a site that turns the app away is read through Apify (fetch/apify_reader.py).
3. A post about something the desk already has (the same link, or the same headline from the website scan or
   news mentions) is merged into that item, so one story is written from both. Otherwise it becomes a new
   desk item.
4. Drafts are started for today's new items, like "Refresh news": the linked article (when readable) and the
   post itself are the sources. A post with no readable link is looked up on Bing News by its headline.
5. Double checks before one draft is written from a post and a page: the page came out within a few days of
   the post, it contains most of the post's opening words (not counting the organization's own name), and an
   AI reader agrees they are the same story. A page failing a check is left out and the Review page says why.
"""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, DeskItem, GeneratedArticle, RawArticle, as_utc
from app.services import daily_desk, org_images, source_photos
from app.services import potomac24_list as p24
from app.services.extract import content_hash, is_document
from app.services.fetch import linkedin_profiles
from app.services.fetch.http import client as fetch_client
from app.services.picked import Pick, _source_for, store_picks

log = logging.getLogger(__name__)

APIFY = "https://api.apify.com/v2"
STATE_KEY = "desk_social"
PLATFORMS = ("linkedin", "facebook")
LABEL = {"linkedin": "LinkedIn", "facebook": "Facebook"}
STUCK_AFTER = timedelta(minutes=30)  # a run "running" this long was lost (the API restarted)
RUN_WAIT = 15 * 60  # seconds to wait for one Apify run
MIN_POST_TEXT = 200  # characters a post needs to be written up on its own (without a readable linked article)
MATCH_WINDOW = timedelta(days=3)  # an item found this recently can be the same story as a post
SAME_STORY_DAYS = timedelta(days=3)  # a post and a page published further apart than this are different stories
MAX_DRAFTS = 30
MAX_POSTS_PER_PAGE = 40  # per page and run, when reading back over earlier days
MAX_SOCIAL_DAYS = 7  # the longest range one press reads (cost)
LINKS_PER_POST = 3  # linked pages tried per post (a report, a program page, a sign-up page)
RELATES_MIN = 0.45  # share of the post's opening words a page must contain to be its story (unrelated ~0.25, same ~0.7)
WEB_TRIES = 5  # web search results opened per post, looking for more pages that tell its story
MAX_PAGES = 4  # pages (besides the post itself) one post's story is written from
UNREAD_MATCH = 0.6  # share of the post's headline words a page the app can't open must show in its search result
APIFY_SEARCH_PAGES = WEB_TRIES  # same-story search results on sites that block the app: all read through Apify

# Links that never lead to an article we can read: the social sites themselves and LinkedIn's shortener.
_SOCIAL_HOSTS = (
    "linkedin.com", "lnkd.in", "licdn.com", "facebook.com", "fb.me", "fb.com", "fbcdn.net", "instagram.com",
    "twitter.com", "x.com", "t.co", "youtube.com", "youtu.be", "tiktok.com", "threads.net",
)
_URL = re.compile(r"https?://[^\s<>\"'()\[\]{}]+", re.I)
_WORD = re.compile(r"[a-z0-9$]+")
_STOP = set(
    "the and for with from that this have has will into about their they them your our its are was were been "
    "after over more most than then when what which while who whom whose why how all any can could may might "
    "must shall should would also just only some such very each other here there these those news today week "
    "announces announced announcing new maryland".split()
)


class SocialError(Exception):
    """Shown to the editor as is."""


class SocialBusy(SocialError):
    pass


class TokenUnusable(SocialError):
    """This Apify token can't run actors now: refused (expired or revoked) or its month's credit is used up.
    A run then moves on to the next token."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind  # refused | used_up


LOW_CREDIT_USD = 0.05  # a token with less than this left this month counts as used up (a press costs 1-7 cents)


# ---- Setup --------------------------------------------------------------------------------------------------
def tokens() -> list[str]:
    """APIFY_TOKEN, one token or several separated by commas (tried in turn)."""
    return get_settings().apify_tokens


def configured() -> bool:
    return bool(tokens())


def pages(db: Session, org_ids=None, stream: str = "p24") -> dict[str, list[dict]]:
    """The list's LinkedIn and Facebook pages Apify can read, with the organization each belongs to.
    org_ids: only those organizations' pages (None: all). stream "medtech": the Maryland MedTech list's."""
    if stream == "medtech":
        from app.services import medtech_news

        return medtech_news.pages(db, org_ids)
    out: dict[str, list[dict]] = {p: [] for p in PLATFORMS}
    for org in p24.load(db).get("organizations") or []:
        if (org.get("group") or "core") != "core":
            continue
        if org_ids is not None and org.get("id") not in org_ids:
            continue
        links = org.get("links") or {}
        for platform in PLATFORMS:
            url = (links.get(platform) or "").strip()
            if not url.startswith("http"):
                continue
            if platform == "linkedin" and "/groups/" in url:  # group posts aren't public
                continue
            out[platform].append({"url": url, "org_id": org.get("id"), "org_name": org.get("name") or url})
    return out


# ---- Apify ----------------------------------------------------------------------------------------------------
def _apify(token: str | None = None) -> httpx.Client:
    token = token or (tokens() or [""])[0]
    return httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(90.0, connect=15.0))


def _check(r: httpx.Response) -> None:
    if r.status_code < 400:
        return
    try:
        err = r.json().get("error") or {}
    except ValueError:
        err = {}
    kind, msg = str(err.get("type") or ""), str(err.get("message") or "")
    low = f"{kind} {msg}".lower()
    if r.status_code == 401:
        raise TokenUnusable("Apify refused the token (expired or revoked).", "refused")
    if r.status_code == 402 or "usage" in low or "credit" in low:
        raise TokenUnusable("This token's Apify credit for the month is used up.", "used_up")
    raise SocialError(f"Apify answered HTTP {r.status_code}{': ' + msg[:200] if msg else ''}.")


def run_actor(http: httpx.Client, actor: str, payload: dict, max_items: int, timeout_secs: int | None = None,
              memory_mb: int | None = None) -> list[dict]:
    """Start an actor, wait for it, return its dataset items. Raises SocialError. timeout_secs: Apify stops the
    run after this long; memory_mb: the run's memory (less costs less); the actor's own defaults otherwise."""
    s = get_settings()
    params = {"maxItems": max_items, "maxTotalChargeUsd": s.apify_max_charge_usd}
    if timeout_secs:
        params["timeout"] = timeout_secs
    if memory_mb:
        params["memory"] = memory_mb
    try:
        r = http.post(f"{APIFY}/acts/{actor}/runs", params=params, json=payload)
        _check(r)
        run = r.json()["data"]
        deadline = time.monotonic() + RUN_WAIT
        while run.get("status") in ("READY", "RUNNING", "TIMING-OUT", "ABORTING"):
            if time.monotonic() > deadline:
                raise SocialError("Apify took more than 15 minutes. Try again later.")
            r = http.get(f"{APIFY}/actor-runs/{run['id']}", params={"waitForFinish": 60})
            _check(r)
            run = r.json()["data"]
        r = http.get(f"{APIFY}/datasets/{run['defaultDatasetId']}/items", params={"clean": "true", "format": "json"})
        _check(r)
        items = r.json()
    except httpx.HTTPError as e:
        raise SocialError(f"Couldn't reach Apify ({type(e).__name__}).") from e
    if run.get("status") != "SUCCEEDED" and not items:
        raise SocialError(f"The Apify run ended {str(run.get('status')).lower()} without posts.")
    return [i for i in items if isinstance(i, dict)]


def check_token(token: str, index: int) -> dict:
    """Ask Apify about one token: working | refused (expired or revoked) | used_up (no credit left this month)
    | unreachable. Never returns the token itself."""
    out = {"key": f"token #{index + 1}", "state": "unreachable", "username": None, "used_usd": None, "limit_usd": None,
           "resets_at": None, "message": None}
    try:
        with _apify(token) as http:
            r = http.get(f"{APIFY}/users/me/limits")
            if r.status_code == 401:
                return {**out, "state": "refused", "message": "Apify refused this token (expired or revoked). Make a new one in Apify Console > Settings > API & Integrations."}
            if r.status_code >= 400:
                return {**out, "message": f"Apify answered HTTP {r.status_code}."}
            data = r.json().get("data") or {}
            me = http.get(f"{APIFY}/users/me")
            username = (me.json().get("data") or {}).get("username") if me.status_code < 400 else None
    except (httpx.HTTPError, ValueError) as e:
        return {**out, "message": f"Couldn't reach Apify ({type(e).__name__})."}
    used = (data.get("current") or {}).get("monthlyUsageUsd")
    limit = (data.get("limits") or {}).get("maxMonthlyUsageUsd")
    resets = (data.get("monthlyUsageCycle") or {}).get("endAt")
    out.update(username=username, resets_at=resets, used_usd=round(float(used), 2) if used is not None else None,
               limit_usd=float(limit) if limit is not None else None, state="working")
    if used is not None and limit is not None and float(limit) - float(used) < LOW_CREDIT_USD:
        out.update(state="used_up", message="This month's credit is used up; it comes back when the month resets.")
    return out


def tokens_status() -> list[dict]:
    return [check_token(t, i) for i, t in enumerate(tokens())]


def summary(statuses: list[dict]) -> dict:
    """Counts by state, and money used and left this month across the tokens Apify answered for."""
    counted = [t for t in statuses if t["used_usd"] is not None and t["limit_usd"] is not None]
    resets = sorted(t["resets_at"] for t in statuses if t["resets_at"])
    return {
        "total": len(statuses),
        **{state: sum(1 for t in statuses if t["state"] == state) for state in ("working", "refused", "used_up", "unreachable")},
        "used_usd": round(sum(t["used_usd"] for t in counted), 2) if counted else None,
        "limit_usd": round(sum(t["limit_usd"] for t in counted), 2) if counted else None,
        "left_usd": round(sum(max(0.0, t["limit_usd"] - t["used_usd"]) for t in counted if t["state"] == "working"), 2) if counted else None,
        "resets_at": resets[0] if resets else None,
    }


def usable_order(statuses: list[dict]) -> list[str]:
    """Tokens to try, most credit left first; ones Apify couldn't be asked about last. Raises SocialError when
    none can run."""
    all_tokens = tokens()
    working = sorted((t for t in statuses if t["state"] == "working"),
                     key=lambda t: -((t["limit_usd"] or 0) - (t["used_usd"] or 0)))
    unknown = [t for t in statuses if t["state"] == "unreachable"]
    order = [all_tokens[int(t["key"].split("#")[1]) - 1] for t in working + unknown]
    if not order:
        sm = summary(statuses)
        parts = [f"{sm['refused']} expired or revoked" if sm["refused"] else None,
                 f"{sm['used_up']} out of credit this month" if sm["used_up"] else None]
        which = "The Apify token is" if len(statuses) == 1 else f"All {len(statuses)} Apify tokens are"
        raise SocialError(f"{which} unusable ({', '.join(p for p in parts if p)}). See Settings > Apify tokens.")
    return order


# ---- Reading posts ------------------------------------------------------------------------------------------
def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


_PLATFORM_HOSTS = {
    "linkedin": ("linkedin.com", "lnkd.in"),
    "facebook": ("facebook.com", "fb.com", "fb.watch"),
    "instagram": ("instagram.com",),
}


def platform_of(url: str | None) -> str | None:
    """linkedin | facebook | instagram for a link to that site, else None."""
    h = _host(url or "")
    for platform, hosts in _PLATFORM_HOSTS.items():
        if any(h == d or h.endswith("." + d) for d in hosts):
            return platform
    return None


def post_links(urls) -> list[dict]:
    """[{platform, url}] for the social media posts among these links, in order, each once."""
    out, seen = [], set()
    for url in urls:
        platform = platform_of(url)
        if platform and url not in seen:
            seen.add(url)
            out.append({"platform": platform, "url": url})
    return out


def _is_social(url: str) -> bool:
    h = _host(url)
    return any(h == d or h.endswith("." + d) for d in _SOCIAL_HOSTS)


def _norm_page(url: str) -> str:
    p = urlparse(url.strip())
    return f"{(p.hostname or '').lower().removeprefix('www.').removeprefix('m.')}{p.path.rstrip('/').lower()}"


def _li_slug(url: str) -> str | None:
    m = re.search(r"linkedin\.com/(?:company|school|showcase|in)/([^/?#]+)", url or "", re.I)
    return m.group(1).lower() if m else None


def is_article_link(url: str) -> bool:
    """A link that can lead to a story: not a bare home page. LinkedIn turns words that look like web addresses
    into links ("Technical.ly" -> http://Technical.ly, "Mo.Na. Gems" -> http://Mo.Na), and a home page is never
    the article anyway."""
    p = urlparse(url)
    return bool(p.path.strip("/") or p.query)


def unwrap(url: str) -> str:
    """The real address inside Facebook's redirect link (l.facebook.com/l.php?u=...), else the link itself."""
    p = urlparse(url)
    if (p.hostname or "").lower() in ("l.facebook.com", "lm.facebook.com") and p.path == "/l.php":
        real = parse_qs(p.query).get("u", [""])[0]
        if real.lower().startswith("http"):
            return real
    return url


def _links(text: str, extra: list[str]) -> tuple[list[str], list[str]]:
    """(article links to read, LinkedIn short links to open first), in order, without repeats."""
    readable, short = [], []
    for raw in [*extra, *_URL.findall(text or "")]:
        url = unwrap(html.unescape(raw).rstrip(".,;:!?…"))
        if not url.lower().startswith("http"):
            continue
        if _host(url) == "lnkd.in":
            if url not in short:
                short.append(url)
        elif not _is_social(url) and is_article_link(url) and url not in readable:
            readable.append(url)
    return readable, short


def _urls_in(value, out: list[str]) -> None:
    """Every http(s) string inside a JSON value (LinkedIn's shared-article fields vary between actor versions)."""
    if isinstance(value, str):
        if value.startswith("http"):
            out.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            _urls_in(v, out)
    elif isinstance(value, list):
        for v in value:
            _urls_in(v, out)


_EXTERNAL_LINK = re.compile(r'<a\b[^>]*data-tracking-control-name="external_url_click"[^>]*>', re.I)
_HREF = re.compile(r'href="([^"]+)"', re.I)
_short_cache: dict[str, str | None] = {}


def resolve_short(url: str, http: httpx.Client) -> str | None:
    """Where a LinkedIn short link (lnkd.in) leads: None when it leads back to LinkedIn or nowhere. LinkedIn's
    robots.txt forbids programs this; the owner chose to open them anyway (2026-12-21). lnkd.in answers with a
    redirect or with its "This link will take you to a page that's not on LinkedIn" page, which names the address.
    Raises httpx.HTTPError when lnkd.in can't be reached (try again later)."""
    if url in _short_cache:
        return _short_cache[url]
    real, at = None, url
    for _ in range(3):
        r = http.get(at, follow_redirects=False)
        if r.is_redirect:
            at = urljoin(at, r.headers.get("location") or "")
            if _host(at) == "lnkd.in":
                continue
            real = at
        elif r.status_code == 200:
            tag = _EXTERNAL_LINK.search(r.text)
            href = _HREF.search(tag.group(0)) if tag else None
            real = html.unescape(href.group(1)).strip() if href else None
        elif r.status_code >= 500 or r.status_code == 429:
            raise httpx.HTTPStatusError(f"lnkd.in answered {r.status_code}", request=r.request, response=r)
        break
    if real and (not real.lower().startswith("http") or _is_social(real)):
        real = None
    _short_cache[url] = real
    return real


def expand_links(note: dict) -> bool:
    """Open the post's LinkedIn short links: the addresses they lead to join its readable links (note["links"]), and
    note["short_map"] keeps which short link led where (None: nowhere readable). True when the note changed."""
    smap = dict(note.get("short_map") or {})
    todo = [u for u in note.get("short_links") or [] if u not in smap]
    if not todo:
        return False
    with fetch_client() as http:
        for i, short in enumerate(todo):
            if i:
                time.sleep(0.3)
            try:
                smap[short] = resolve_short(short, http)
            except httpx.HTTPError as e:  # not remembered: tried again next time
                log.info("Couldn't open LinkedIn short link %s: %s", short, e)
    note["short_map"] = smap
    links = list(note.get("links") or [])
    for short in note.get("short_links") or []:
        real = smap.get(short)
        if real and is_article_link(real) and real not in links:
            links.append(real)
    note["links"] = links
    return True


def _when(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
            n = float(value)
            return datetime.fromtimestamp(n / 1000 if n > 1e11 else n, timezone.utc)
        return as_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (ValueError, OSError, OverflowError):
        return None


def activity_time(url: str) -> datetime | None:
    """A LinkedIn post's time from the number in its link: the top 41 bits are Unix milliseconds."""
    m = re.search(r"(?:activity|share|ugcPost)[-:](\d{18,20})", url or "")
    if not m:
        return None
    n = int(m.group(1))
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=n >> (n.bit_length() - 41))


def _title(text: str) -> str:
    for line in (text or "").splitlines():
        line = " ".join(line.split()).strip(" -–—•*#")
        if len(line) >= 12:
            if len(line) > 160:
                line = line[:160].rsplit(" ", 1)[0] + "…"
            return line
    return " ".join((text or "").split())[:160] or "Social post"


# A photo's page on the platform (facebook.com/photo/?fbid=...), not the picture: a browser can't show it as one.
_PHOTO_PAGE = re.compile(r"https?://(?:[a-z]+\.)?(?:facebook|linkedin|instagram)\.com/", re.I)


def _picture(v) -> str | None:
    if isinstance(v, dict):
        v = v.get("uri") or v.get("url")
    return v if isinstance(v, str) and v.startswith("http") and not _PHOTO_PAGE.match(v) else None


def _first_image(*candidates) -> str | None:
    """The picture file of the first candidate that has one. Facebook gives each photo its page ("url") and the
    picture itself ("photo_image", "thumbnail" on fbcdn.net): the picture, never the page."""
    for c in candidates:
        if isinstance(c, dict):
            for k in ("photo_image", "url", "uri", "src", "image", "thumbnail"):
                v = _picture(c.get(k))
                if v:
                    return v
        elif _picture(c):
            return c
    return None


def _all_images(items: list, limit: int = 4) -> list[str]:
    """Every picture of a post (a post can carry several), first ones first."""
    out: list[str] = []
    for it in items or []:
        url = _first_image(it)
        if url and url not in out:
            out.append(url)
        if len(out) >= limit:
            break
    return out


def from_linkedin(item: dict, page_list: list[dict]) -> dict | None:
    url = item.get("linkedinUrl") or item.get("url") or (item.get("socialContent") or {}).get("shareUrl")
    text = (item.get("content") or item.get("text") or "").strip()
    if not url or not text or item.get("type") not in (None, "post"):
        return None
    author = item.get("author") or {}
    posted = item.get("postedAt") or {}
    when = _when(posted.get("date") if isinstance(posted, dict) else posted) or _when(
        posted.get("timestamp") if isinstance(posted, dict) else None
    ) or activity_time(url)
    org = _li_org(item, author, page_list)
    shared: list[str] = []
    _urls_in({k: v for k, v in item.items() if k not in ("author", "linkedinUrl", "socialContent", "engagement")}, shared)
    images = item.get("postImages") or []
    doc = item.get("document") or {}
    cover = ((doc.get("coverPages") or [{}])[0].get("imageUrls") or [None])[0] if isinstance(doc, dict) and doc.get("coverPages") else None
    readable, short = _links(text, [u for u in shared if not _is_social(u)])
    return {
        "platform": "linkedin", "url": url, "text": text, "published_at": when,
        "author": author.get("name") or org["org_name"], **org,
        "image_url": _first_image(*(images if isinstance(images, list) else [images]), cover),
        "images": _all_images(images if isinstance(images, list) else [images]),
        # The page's own logo (LinkedIn shows it beside every post): used on the Potomac24 news card.
        "logo_url": _first_image(author.get("avatar"), author.get("logo"), author.get("logoUrl"), author.get("image"),
                                 author.get("profilePicture")),
        "links": readable, "short_links": short,
        # The people the post names (Maya Fisher in TEDCO's congratulations): their profiles say who they are.
        "people": linkedin_profiles.mentions(item, text),
    }


def _li_org(item: dict, author: dict, page_list: list[dict]) -> dict:
    by_slug = {_li_slug(p["url"]): p for p in page_list if _li_slug(p["url"])}
    for key in ("query", "inputUrl", "targetUrl", "input"):
        v = item.get(key)
        if isinstance(v, dict):  # the actor answers with its own query: {"targetUrl": the page we asked for, ...}
            v = v.get("targetUrl")
        if isinstance(v, str) and _li_slug(v) in by_slug:
            p = by_slug[_li_slug(v)]
            return {"org_id": p["org_id"], "org_name": p["org_name"]}
    for cand in (_li_slug(author.get("linkedinUrl") or ""), (author.get("publicIdentifier") or "").lower(),
                 str(author.get("id") or "").lower(), (author.get("universalName") or "").lower()):
        if cand and cand in by_slug:
            p = by_slug[cand]
            return {"org_id": p["org_id"], "org_name": p["org_name"]}
    name = (author.get("name") or "").strip()
    for p in page_list:
        if name and name.lower() == (p["org_name"] or "").lower():
            return {"org_id": p["org_id"], "org_name": p["org_name"]}
    return {"org_id": None, "org_name": name or "LinkedIn"}


def from_facebook(item: dict, page_list: list[dict]) -> dict | None:
    url, text = item.get("url") or item.get("topLevelUrl"), (item.get("text") or "").strip()
    if not url or not text:
        return None
    when = _when(item.get("time")) or _when(item.get("timestamp"))
    by_page = {_norm_page(p["url"]): p for p in page_list}
    org = None
    for key in ("inputUrl", "facebookUrl", "pageUrl"):
        v = item.get(key)
        if isinstance(v, str) and _norm_page(v) in by_page:
            org = by_page[_norm_page(v)]
            break
    name = item.get("pageName") or (item.get("user") or {}).get("name") or ""
    if org is None:
        org = next((p for p in page_list if name and name.lower() == (p["org_name"] or "").lower()), None)
    extra = [item.get("link") or ""]
    for ref in item.get("textReferences") or []:
        if isinstance(ref, dict):
            extra.append(ref.get("external_url") or (ref.get("web_link") or {}).get("url") or ref.get("url") or "")
    readable, short = _links(text, [u for u in extra if u])
    return {
        "platform": "facebook", "url": url, "text": text, "published_at": when,
        "author": name or (org or {}).get("org_name") or "Facebook",
        "org_id": (org or {}).get("org_id"), "org_name": (org or {}).get("org_name") or name or "Facebook",
        "image_url": _first_image(*(item.get("media") or [])), "images": _all_images(item.get("media") or []),
        "logo_url": _first_image((item.get("user") or {}).get("profilePic"), item.get("pageProfilePic")),
        "links": readable, "short_links": short, "people": linkedin_profiles.in_text(text, *extra),
    }


def fetch_today(db: Session, since: datetime, platforms=PLATFORMS, order: list[str] | None = None,
                until: datetime | None = None, org_ids=None, stream: str = "p24") -> tuple[list[dict], dict, list[str]]:
    """Posts published in [since, until) from the chosen platforms (until: now when None). Returns (posts, pages
    read per platform, errors). One platform failing doesn't stop the other. `order`: the Apify tokens to try."""
    s = get_settings()
    page_map = pages(db, org_ids, stream)
    now = daily_desk._now()
    ended = until is not None and as_utc(until) < now
    # Actors return the newest posts first: reaching back over earlier days needs room for the posts since then.
    days_back = max(1, (daily_desk.eastern_day(now) - daily_desk.eastern_day(since)).days + 1)
    n = min(max(1, s.apify_max_posts_per_page) * days_back, MAX_POSTS_PER_PAGE)
    posts: list[dict] = []
    errors: list[str] = []
    counts = {p: len(page_map[p]) for p in platforms}
    since_et = as_utc(since).astimezone(daily_desk.EASTERN)
    order = list(order or tokens())
    for platform in platforms:
        plist = page_map[platform]
        if not plist:
            continue
        if platform == "linkedin":
            actor, payload = s.apify_linkedin_actor, {
                "targetUrls": [p["url"] for p in plist], "maxPosts": n,
                "postedLimitDate": since_et.isoformat(timespec="milliseconds"),
                "includeReposts": False, "includeQuotePosts": False,
                "scrapeReactions": False, "scrapeComments": False,
            }
        else:
            actor, payload = s.apify_facebook_actor, {
                "startUrls": [{"url": p["url"]} for p in plist], "resultsLimit": n,
                "onlyPostsNewerThan": as_utc(since).strftime("%Y-%m-%dT%H:%M:%S"), "captionText": False,
            }
            if ended:
                payload["onlyPostsOlderThan"] = as_utc(until).strftime("%Y-%m-%dT%H:%M:%S")
        items = None
        for token in list(order):
            try:
                with _apify(token) as http:
                    items = run_actor(http, actor, payload, max_items=n * len(plist))
                break
            except TokenUnusable as e:  # expired or out of credit: drop it for the rest of this run
                log.info("Apify token unusable (%s), trying the next one", e.kind)
                order.remove(token)
            except SocialError as e:
                errors.append(f"{LABEL[platform]}: {e}")
                break
        if items is None:
            if not order:
                errors.append(f"{LABEL[platform]}: no Apify token could run it (expired, revoked or out of credit).")
            continue
        parse = from_linkedin if platform == "linkedin" else from_facebook
        for item in items:
            post = parse(item, plist)
            # Only the chosen days' posts: an actor may return a pinned, older or newer post anyway.
            when = post and post["published_at"] and as_utc(post["published_at"])
            if when and when >= as_utc(since) and (until is None or when < as_utc(until)):
                posts.append(post)
    return posts, counts, errors


# ---- Storing posts on the desk ------------------------------------------------------------------------------
def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if len(w) >= 4 and w not in _STOP}


def same_story(item_title: str, post_text: str, org_name: str | None = None) -> bool:
    """The post talks about the item: most of the item headline's meaningful words are in the post's opening.
    The organization's own name doesn't count: its posts name it all the time, so "Johns Hopkins' Pava Marie
    LaPere Center" in a headline would otherwise match every Pava Center post."""
    head = _words(item_title) - _words(org_name or "")
    if len(head) < 3:
        return False
    return len(head & _words(post_text[:600])) / len(head) >= 0.6


def close_in_time(a: datetime | None, b: datetime | None) -> bool:
    """A post and a page can only be the same story when they came out within a few days of each other
    (a July article is not the story of a December post). Undated ones aren't ruled out."""
    if a is None or b is None:
        return True
    return abs(as_utc(a) - as_utc(b)) <= SAME_STORY_DAYS


def find_match(db: Session, post: dict, now: datetime) -> DeskItem | None:
    """A desk item that is the same story: one of the post's links, or the same headline from the same organization."""
    if post["links"]:
        hit = db.scalar(select(DeskItem).where(DeskItem.url.in_(post["links"]), DeskItem.status != "duplicate"))
        if hit is not None:
            return hit
    if not post["org_id"]:
        return None  # an author who isn't on the list: only a link can tie the post to a story
    q = select(DeskItem).where(
        DeskItem.found_at >= now - MATCH_WINDOW, DeskItem.status != "duplicate",
        DeskItem.channel.notin_(PLATFORMS), DeskItem.org_id == post["org_id"],
    )
    for cand in db.scalars(q):
        if not (same_story(cand.title, post["text"], post.get("org_name") or cand.org_name)
                and close_in_time(cand.published_at, post["published_at"])):
            continue
        # Double check against the story's page when it is stored (always so once it's written): a post merged
        # into a story that already has a draft isn't checked again when it's written.
        page = db.scalar(select(RawArticle).where(RawArticle.url == cand.url))
        if page is not None and page.text:
            ok, why = check_page(page, post["text"], post["published_at"], post.get("org_name") or cand.org_name)
            if not ok:
                log.info("Post %s is not the story of %s: %s", post["url"], cand.url, why)
                continue
        return cand
    # The organization's post of the same story on its other page (TEDCO posts the same text on LinkedIn and
    # Facebook): one story, written once from both posts.
    q = select(DeskItem).where(
        DeskItem.found_at >= now - MATCH_WINDOW, DeskItem.status != "duplicate",
        DeskItem.channel.in_(PLATFORMS), DeskItem.org_id == post["org_id"], DeskItem.url != post["url"],
    )
    for cand in db.scalars(q.order_by(DeskItem.id)):
        cnote = (cand.extra or {}).get("post") or {}
        if close_in_time(cand.published_at, post["published_at"]) and same_post(cnote.get("text") or cand.summary or "", post["text"]):
            return cand
    return None


_URL = re.compile(r"https?://\S+")


def same_post(a: str, b: str) -> bool:
    """Two posts with the same text, links aside (LinkedIn shortens them to lnkd.in, Facebook doesn't): most of
    their meaningful words are shared, and there are enough of them to tell (not "Happy holidays!")."""
    wa, wb = _words(_URL.sub(" ", a or "")), _words(_URL.sub(" ", b or ""))
    if min(len(wa), len(wb)) < 8:
        return False
    return len(wa & wb) / len(wa | wb) >= 0.6


def match_post_item(db: Session, item: dict, now: datetime) -> DeskItem | None:
    """The reverse of find_match: a LinkedIn/Facebook post item already on the desk that is the same story as
    website news found now. The post linked to the page, or the news headline is in the post's opening."""
    url, title = item.get("url") or "", item.get("title") or ""
    q = select(DeskItem).where(
        DeskItem.found_at >= now - MATCH_WINDOW, DeskItem.channel.in_(PLATFORMS),
        DeskItem.status.notin_(("duplicate", "dismissed")),
    )
    if item.get("org_id"):
        q = q.where(DeskItem.org_id == item["org_id"])
    for cand in db.scalars(q):
        note = (cand.extra or {}).get("post") or {}
        if url and url in (note.get("links") or []):
            return cand
        if same_story(title, note.get("text") or cand.summary or "", cand.org_name or item.get("org_name")) and close_in_time(
            item.get("published_at"), cand.published_at
        ):
            return cand
    return None


def website_url(item: DeskItem, sources: list[RawArticle] | None = None) -> str | None:
    """The website page behind a desk item: its own page, website news joined to its post, or (once drafted) a
    source that isn't a social post. None when the story is known only from social media."""
    if item.channel not in PLATFORMS:
        return item.url
    for w in (item.extra or {}).get("websites") or []:
        if w.get("url"):
            return w["url"]
    return next((s.url for s in sources or [] if s.url and not platform_of(s.url)), None)


def _post_note(post: dict) -> dict:
    return {
        "platform": post["platform"], "url": post["url"], "author": post["author"], "text": post["text"][:6000],
        "published_at": post["published_at"].isoformat() if post["published_at"] else None,
        "links": post["links"], "short_links": post["short_links"],
        "image_url": (post.get("image_url") or None) and post["image_url"][:1500],
        "images": [u[:1500] for u in post.get("images") or []][:4],
        "logo_url": (post.get("logo_url") or None) and post["logo_url"][:1500],
        "people": (post.get("people") or [])[:linkedin_profiles.PER_POST],
    }


def store(db: Session, posts: list[dict], now: datetime, stream: str = "p24") -> tuple[dict, list[int]]:
    """Add each post not seen before. Returns (counts, ids of the desk items to write now)."""
    stats = {"posts": len(posts), "new": 0, "merged": 0, "seen": 0, "short": 0}
    to_write: list[int] = []
    for post in sorted(posts, key=lambda p: p["published_at"]):
        url = post["url"][:1500]
        if db.scalar(select(DeskItem.id).where(DeskItem.url == url)) is not None:
            stats["seen"] += 1
            continue
        note = _post_note(post)
        org_images.remember_logo(db, post.get("org_id"), note["logo_url"], post["platform"])
        match = find_match(db, post, now)
        base = dict(
            url=url, title=_title(post["text"])[:800], summary=post["text"][:1000], org_id=post["org_id"],
            org_name=(post["org_name"] or LABEL[post["platform"]])[:300], channel=post["platform"],
            published_at=post["published_at"], image_url=(post["image_url"] or None) and post["image_url"][:1500],
            attempts=0, found_at=now, stream=stream,
        )
        base["title_key"] = daily_desk.title_key(base["title"])
        if match is not None:
            # Same story as an item the desk already has: the post becomes one more source of that item.
            extra = dict(match.extra or {})
            extra["social_posts"] = [*(extra.get("social_posts") or []), note]
            match.extra = extra
            db.add(DeskItem(**base, section=match.section, extra={"merged_into": match.id, **note}, status="duplicate",
                            error=f"Same story as “{match.title[:200]}”: added to it as a source."))
            stats["merged"] += 1
            if match.article_id:
                add_to_draft(db, match.article_id, post_source(db, note, base["org_name"], base["title"]), note["platform"])
            if match.status in daily_desk.WRITABLE and match.article_id is None:
                to_write.append(match.id)
            continue
        writable = bool(post["links"]) or bool(note["people"]) or len(post["text"]) >= MIN_POST_TEXT
        section = daily_desk.classify({"title": base["title"], "summary": post["text"]})
        item = DeskItem(**base, section=section, extra={"post": note}, status="queued" if writable else "older",
                        error=None if writable else "A short post with no readable link: write it by hand if it's news.")
        db.add(item)
        db.flush()
        stats["new"] += 1
        if writable:
            to_write.append(item.id)
        else:
            stats["short"] += 1
    db.commit()
    return stats, list(dict.fromkeys(to_write))


# ---- Writing ------------------------------------------------------------------------------------------------
def _post_text(note: dict, org_name: str) -> str:
    when = _when(note.get("published_at"))
    day = f" on {when.astimezone(daily_desk.EASTERN):%B} {when.astimezone(daily_desk.EASTERN).day}, {when.year}" if when else ""
    # No platform name here: it would end up in the facts and then in the story ("TEDCO said on LinkedIn").
    lines = [f"{note.get('author') or org_name} announced{day}:", "", note["text"]]
    if note.get("short_links"):
        smap = note.get("short_map") or {}
        lines += ["", "Links in the post: " + ", ".join(smap.get(u) or u for u in note["short_links"])]
    return "\n".join(lines)


def post_link_list(note: dict) -> list[dict]:
    """The post's links (its readable ones and LinkedIn's short ones, which readers can still open), each
    marked apply / register / donate / ... by the words around it in the post."""
    from app.services.links import text_links

    text, smap = note.get("text") or "", note.get("short_map") or {}
    for short, real in smap.items():  # the real address where the short link said "Register here: https://lnkd.in/..."
        if real:
            text = text.replace(short, real)
    unresolved = [u for u in note.get("short_links") or [] if not smap.get(u)]
    return text_links(text, [*(note.get("links") or []), *unresolved])


def post_source(db: Session, note: dict, org_name: str, title: str) -> RawArticle:
    """The post itself as a source article (credited to the organization's page). The post's own photo goes
    with it, so the draft shows the real picture (and the AI picture is remade from it) instead of a drawing."""
    text = _post_text(note, org_name)
    image = note.get("image_url") or None
    links = post_link_list(note)
    existing = db.scalar(select(RawArticle).where(RawArticle.url == note["url"]))
    if existing is not None:
        existing.text, existing.content_hash, existing.status = text, content_hash(text), "picked"
        existing.image_url = existing.image_url or image
        existing.links = links or existing.links
        existing.images = source_photos.from_urls(note.get("images"))
        return existing
    outlet = f"{org_name} on {LABEL.get(note.get('platform'), 'social media')}"
    src = _source_for(db, Pick(url=note["url"], title=title, outlet=outlet, category="Business"))
    raw = RawArticle(
        source_id=src.id, url=note["url"], title=title[:800], published_at=_when(note.get("published_at")),
        feed_summary=note["text"][:1000], text=text, image_url=image, content_hash=content_hash(text), status="picked",
        links=links or None, images=source_photos.from_urls(note.get("images")),
    )
    raw.source = src
    db.add(raw)
    db.flush()
    return raw


def relates(page_text: str, post_text: str, org_name: str | None = None) -> float:
    """Share of the post's opening words (its headline and first lines, not the organization's own name) that
    are in the page. A page about the post's story scores about 0.7; another story about the same organization
    about 0.25. 1.0 when the post is too short to judge."""
    key = _words((post_text or "")[:300]) - _words(org_name or "")
    if len(key) < 4:
        return 1.0
    return len(key & _words(page_text)) / len(key)


SAME_STORY_SYSTEM = """You check sources for a news desk. You get a social media POST and a web PAGE.
Decide whether the PAGE reports the same specific news the POST is about: the same announcement, award, event,
launch, funding, report or guide. Sharing the same organization, people or topic is NOT enough; a page about an
earlier or different development is NOT the same story, even when it is related.
Reply with JSON only: {"same_story": true or false, "why": "one short sentence"}"""


def ai_same_story(post_text: str, post_time: datetime | None, page: RawArticle) -> tuple[bool | None, str]:
    """(same story?, why) from an AI reader; (None, "") when no AI answered (the word checks then decide)."""
    from app.services.llm.router import LLMError, get_router

    def day(dt: datetime | None) -> str:
        return f"{as_utc(dt):%B %d, %Y}" if dt else "date unknown"

    outlet = page.source.name if page.source else _host(page.url)
    user = (
        f"POST ({day(post_time)}):\n{(post_text or '')[:1500]}\n\n"
        f"PAGE ({outlet}, {day(page.published_at)}): {page.title}\n{(page.text or '')[:3000]}"
    )
    try:
        data, _ = get_router().complete_json("same_story", SAME_STORY_SYSTEM, user)
    except LLMError as e:
        log.info("Same-story check unavailable for %s: %s", page.url, e)
        return None, ""
    verdict = data.get("same_story")
    if isinstance(verdict, str):
        verdict = verdict.strip().lower() in ("true", "yes")
    return (bool(verdict) if verdict is not None else None), str(data.get("why") or "")[:300]


LINKED_SYSTEM = """You check sources for a news desk. A news item (a social media POST or a web ARTICLE) links to a
PAGE (a web page, or a document such as a report). Say what the PAGE is to the news item:
- "story": it is the news the item is about, or the full report, study, announcement or document the item highlights;
- "background": it describes the same organization or program in general (an about page, a program page), not this news;
- "other": it is about something else (another story, a related article, a general site page).
Reply with JSON only: {"role": "story" or "background" or "other", "why": "one short sentence"}"""


def ai_linked_role(post_text: str, post_time: datetime | None, page: RawArticle, item_kind: str = "POST"
                   ) -> tuple[str | None, str]:
    """(story | background | other, why) for a page a post or article links to; (None, "") when no AI answered."""
    from app.services.llm.router import LLMError, get_router

    when = f"{as_utc(post_time):%B %d, %Y}" if post_time else "date unknown"
    kind = "DOCUMENT" if is_document(page.text) else "PAGE"
    user = f"{item_kind} ({when}):\n{(post_text or '')[:1500]}\n\n{kind}: {page.title}\n{(page.text or '')[:3500]}"
    try:
        data, _ = get_router().complete_json("same_story", LINKED_SYSTEM, user)
    except LLMError as e:
        log.info("Linked-page check unavailable for %s: %s", page.url, e)
        return None, ""
    role = str(data.get("role") or "").strip().lower()
    return (role if role in ("story", "background", "other") else None), str(data.get("why") or "")[:300]


def check_linked(page: RawArticle, post_text: str, post_time: datetime | None, item_kind: str = "POST"
                 ) -> tuple[bool, str, str]:
    """A page the post (or article) itself links to: (ok, why not, role). Its news, the report it highlights, or
    background on the organization or program (a "Learn more about ..." link) all go into the draft; only a page an
    AI reader says is about something else is left out."""
    role, why = ai_linked_role(post_text, post_time, page, item_kind)
    if role == "other":
        return False, f"AI check: {why or 'a different story'}", role
    return True, "", role or "story"


def check_page(page: RawArticle, post_text: str, post_time: datetime | None, org_name: str | None,
               linked: bool = False) -> tuple[bool, str]:
    """Double checks that a page tells the post's story: (ok, why not). A page the post links to itself is
    only refused when the AI reader says it's another story; a page matched by its headline must also be from
    the same days and share most of the post's opening words."""
    if not linked:
        if not close_in_time(page.published_at, post_time):
            when = f"{as_utc(page.published_at):%B %d, %Y}" if page.published_at else "another date"
            return False, f"Published {when}, not within {SAME_STORY_DAYS.days} days of the post."
        score = relates(page.text or "", post_text, org_name)
        if score < RELATES_MIN:
            return False, f"Only {round(score * 100)}% of the post's opening words are in the page: a different story."
    same, why = ai_same_story(post_text, post_time, page)
    if same is False:
        return False, f"AI check: {why or 'a different story'}"
    return True, ""


def _left(page: RawArticle, why: str) -> dict:
    return {"url": page.url, "title": (page.title or "")[:300], "why": why}


def add_to_draft(db: Session, article_id: int, raw: RawArticle, kind: str) -> bool:
    """A source of the same story that arrived after its draft was written (a post, or the organization's website
    page) joins that draft: it is listed with the draft's sources, Rewrite uses it, and the Review page says so.
    The draft's text isn't rewritten on its own: the editor may have edited it."""
    gen = db.get(GeneratedArticle, article_id)
    if gen is None:
        return False
    if raw not in gen.sources:
        gen.sources.append(raw)
    fc = dict(gen.fact_check or {})
    sc = dict(fc.get("source_check") or {"left_out": [], "found_on_web": None})
    later = [a for a in sc.get("added_later") or [] if a.get("url") != raw.url]
    sc["added_later"] = [*later, {"url": raw.url, "title": (raw.title or "")[:300], "kind": kind}]
    fc["source_check"] = sc
    gen.fact_check = fc
    return True


def join_page_to_written_post(db: Session, post_item: DeskItem, url: str, title: str) -> bool:
    """Website news found after its post's draft was written: read the page, double check it is the post's
    story, and add it to that draft. False (not joined: it stays its own story) when it can't be read or fails."""
    note = (post_item.extra or {}).get("post") or {}
    found, _ = store_picks(db, [Pick(url=url, title=title, outlet=_host(url), category="Business")])
    if not found:
        return False
    ok, why = check_page(found[0], note.get("text") or post_item.summary or "", _when(note.get("published_at")) or post_item.published_at,
                         post_item.org_name)
    if not ok:
        log.info("Website page %s is not the story of post %s: %s", url, post_item.url, why)
        return False
    return add_to_draft(db, post_item.article_id, found[0], "website")


def release(db: Session, url: str, item: DeskItem) -> bool:
    """A post or website page that was merged into `item`, but that the double checks refused, becomes its own
    story again (queued, so the hourly run writes it; listed with Write draft when automatic news is off) instead of staying a "duplicate" nobody writes. True when
    it was released."""
    d = db.scalar(select(DeskItem).where(DeskItem.url == url[:1500], DeskItem.status == "duplicate"))
    if d is None or (d.extra or {}).get("merged_into") != item.id:
        return False
    rest = {k: v for k, v in (d.extra or {}).items() if k != "merged_into"}
    extra = dict(item.extra or {})
    if d.channel in PLATFORMS:
        d.extra = {"post": rest, "released_from": item.id}
        writable = bool(rest.get("links")) or len(rest.get("text") or "") >= MIN_POST_TEXT
        extra["social_posts"] = [n for n in extra.get("social_posts") or [] if n.get("url") != d.url]
    else:
        d.extra = {**rest, "released_from": item.id}
        lookback = timedelta(hours=get_settings().desk_lookback_hours)
        writable = daily_desk.is_fresh({"published_at": d.published_at, "event_start": d.event_start}, daily_desk._now(), lookback)
        extra["websites"] = [w for w in extra.get("websites") or [] if w.get("url") != d.url]
    item.extra = extra
    d.status = "queued" if writable and daily_desk.auto_news_enabled(db) else "older"
    d.error = f"Not the same story as “{item.title[:200]}”: kept as its own story."
    db.commit()  # kept even when this item then turns out to have nothing to write from (DeskSkip rolls back)
    return True


def search_query(post_text: str, org_name: str | None = None) -> str:
    """The post's headline as a news search: its first meaningful line, at most 12 words, with the organization's
    name in front when the line doesn't name it (posts often start "Exciting news!")."""
    words = re.findall(r"[\w$][\w$'’.&-]*", _title(post_text).rstrip("…"))
    org = " ".join((org_name or "").split()[:4])
    if org and org.casefold() not in " ".join(words).casefold() and len(words) >= 3:
        return " ".join([*org.split(), *words][:12])
    return " ".join(words[:12])


def web_lookup(post_text: str, post_time: datetime | None, org_name: str | None) -> dict:
    """Search the web for the post's story (DuckDuckGo, Bing News, Google through Apify and any other search
    switched on: services/websearch.py). Returns {"query", "providers", "errors", "results", "fits"}: every result
    with why it was set aside ("results", kept on the draft so the editor sees what was searched and found), and
    the ones that could be the post's story ("fits": not a social site, most of their headline's words in the
    post's opening, published within a few days of it). Undated results (DuckDuckGo gives none) come after the
    dated ones; their page must show a date (sources_for_post_item)."""
    from app.services import websearch

    query = search_query(post_text, org_name)
    out: dict = {"query": query, "providers": [], "errors": {}, "results": [], "fits": [],
                 "searched_at": daily_desk._now().isoformat()}
    if len(query.split()) < 3:
        out["note"] = "The post's first line is too short to search for."
        return out
    try:
        res = websearch.search(query, limit=10)
    except Exception as e:  # noqa: BLE001 - a failed search just means no web source
        log.info("News search failed for %r: %s", query, e)
        out["errors"] = {"search": f"{type(e).__name__}: {e}"[:300]}
        return out
    out["providers"], out["errors"] = res["used"], res["errors"]
    fits = []
    for h in res["hits"]:
        if not h.url:
            continue
        if _is_social(h.url):
            why = "A social media page."
        elif not is_article_link(h.url):
            why = "Not a news page (a home page, listing or file)."
        elif not close_in_time(h.published_at, post_time):
            why = f"Published {as_utc(h.published_at):%B %d, %Y}, not within {SAME_STORY_DAYS.days} days of the post."
        elif not same_story(h.title or "", post_text, org_name):
            why = "Its headline is about something else."
        else:
            why = None
            fits.append(h)
        out["results"].append({
            "url": h.url, "title": (h.title or "")[:300], "outlet": h.source or _host(h.url),
            "published_at": h.published_at.isoformat() if h.published_at else None, "providers": h.providers,
            "outcome": "skipped" if why else "not_opened", "why": why or "", "image_url": h.image_url,
        })
    out["fits"] = [h for h in fits if h.published_at] + [h for h in fits if not h.published_at]
    return out


def web_candidates(post_text: str, post_time: datetime | None, org_name: str | None) -> list:
    """The web search results that could be the post's story (see web_lookup)."""
    return web_lookup(post_text, post_time, org_name)["fits"]


def _read_links(db: Session, item: DeskItem, tries: list[tuple[str, bool]], text: str, when: datetime | None,
                check: dict, shorts: dict | None = None, item_kind: str = "POST"
                ) -> tuple[list[RawArticle], list[str], list[dict]]:
    """Read and check the pages a post or article links to (linked=True) and website news that joined a post
    (linked=False): (pages that go into the draft, addresses of those that are only background, a row per address
    for the Review page). Pages the site won't give the app are read through Apify, all at once."""
    if not tries:
        return [], [], []
    found, skipped = store_picks(db, [Pick(url=u, title="" if linked else item.title, outlet=_host(u) or "Linked page",
                                           category="Business") for u, linked in tries], via_apify=True)
    by_url = {r.url: r for r in found}
    why_not = {sk.url: sk.reason for sk in skipped}
    pages: list[RawArticle] = []
    background: list[str] = []
    report: list[dict] = []
    joined = {u for u, linked in tries if not linked}
    for url, linked in tries:
        raw = by_url.get(url)
        row = {"url": url, "short": (shorts or {}).get(url), "title": (raw.title if raw else "")[:300], "linked": linked,
               "document": bool(raw and is_document(raw.text))}
        if raw is None:
            report.append({**row, "outcome": "unreadable", "why": (why_not.get(url) or "No readable text.")[:300]})
            continue
        if len(pages) >= MAX_PAGES:
            report.append({**row, "outcome": "not_used", "why": "Enough pages were already found."})
            continue
        if linked:
            ok, why, role = check_linked(raw, text, when, item_kind)
        else:
            (ok, why), role = check_page(raw, text, when, item.org_name), "story"
        if ok:
            pages.append(raw)
            if role == "background":
                background.append(raw.url)
            report.append({**row, "outcome": "background" if role == "background" else "used", "why": ""})
            continue
        report.append({**row, "outcome": "other_story", "why": why})
        check["left_out"].append({**_left(raw, why), "own_story": url in joined and release(db, url, item)})
    # The report or the news itself first, background pages last.
    pages.sort(key=lambda r: r.url in background)
    return pages, background, report


def post_link_pages(db: Session, item: DeskItem, note: dict, check: dict, have: list[RawArticle] | None = None,
                    done: list[str] | None = None) -> tuple[list[RawArticle], list[str], list[dict]]:
    """The pages a post shares (its report, its "learn more" page) and website news that joined it, read and
    checked (see _read_links; "linked" marks the post's own links in the rows).
    `have`: the draft's sources already, `done`: links already tried for it (a rewrite): not read or listed again."""
    text = note.get("text") or item.summary or ""
    post_time = _when(note.get("published_at")) or item.published_at
    own_links = [u for u in note.get("links") or [] if is_article_link(u)][:LINKS_PER_POST]
    joined = [w["url"] for w in (item.extra or {}).get("websites") or [] if w.get("url")]
    had = {_norm_page(r.url) for r in have or []} | {_norm_page(u) for u in done or []}
    # Website news found later for the same story comes first: it's the organization's own account.
    tries = [(u, u in own_links) for u in dict.fromkeys(joined + own_links) if _norm_page(u) not in had]
    shorts = {real: short for short, real in (note.get("short_map") or {}).items() if real}
    return _read_links(db, item, tries, text, post_time, check, shorts)


# Links in an article that may be the story's own documents: the report, the study, the full announcement, the
# program's page. Other links in the body (companies, people, related stories) aren't followed.
_DOC_TEXT = re.compile(
    r"\b(report|study|survey|findings|white ?paper|fact ?sheet|brochure|full (?:text|release|announcement|list|details)|"
    r"press release|learn more|more information|program (?:page|details)|guide|toolkit|data)\b", re.I)


def linked_documents(page: RawArticle) -> list[str]:
    """Addresses in an article's body that may be its story's own documents (PDF files, and links whose words say
    report / study / learn more / ...), at most LINKS_PER_POST. Sign-up and donate links are left to the action box."""
    out: list[str] = []
    for link in page.links or []:
        url = link.get("url") or ""
        if link.get("in") == "page" or link.get("kind") not in (None, "link") or not url.lower().startswith("http"):
            continue
        if _is_social(url) or not is_article_link(url) or _norm_page(url) == _norm_page(page.url or ""):
            continue
        if urlparse(url).path.lower().endswith(".pdf") or _DOC_TEXT.search(link.get("text") or ""):
            out.append(url)
    return list(dict.fromkeys(out))[:LINKS_PER_POST]


def story_link_pages(db: Session, item: DeskItem, page: RawArticle, check: dict, have: list[RawArticle] | None = None,
                     done: list[str] | None = None) -> tuple[list[RawArticle], list[str], list[dict]]:
    """A website story's own documents (the report its article links to, the program's page), read and checked
    like a post's links: the same story or a report → combined; the organization's or program's page →
    background only; anything else → left out."""
    had = {_norm_page(r.url) for r in have or []} | {_norm_page(u) for u in done or []}
    tries = [(u, True) for u in linked_documents(page) if _norm_page(u) not in had]
    return _read_links(db, item, tries, page.text or item.summary or "", page.published_at or item.published_at,
                       check, item_kind="ARTICLE")


def sources_for_post_item(db: Session, item: DeskItem) -> tuple[list[RawArticle], dict]:
    """A desk item made from a post: (sources, source check). The sources are every page that passed the
    checks (website news joined to the post, pages the post links to, and pages the web search found that tell
    the same story), up to MAX_PAGES, then the post itself: the draft combines them all.
    Raises DeskSkip when there is nothing to write from."""
    note = dict((item.extra or {}).get("post") or {})  # a copy: changed below, then saved as a new value
    text = note.get("text") or item.summary or ""
    post_time = _when(note.get("published_at")) or item.published_at
    check: dict = {"left_out": [], "found_on_web": None, "on_web": []}
    if expand_links(note):  # LinkedIn short links opened: kept, so the next rewrite doesn't open them again
        item.extra = {**(item.extra or {}), "post": note}
    siblings = sibling_posts(item)
    pages, background, post_links = post_link_pages(db, item, with_sibling_links(note, siblings), check)
    seen: set[str] = {_norm_page(u["url"]) for u in post_links}
    if any(u["linked"] for u in post_links):
        check["post_links"] = [u for u in post_links if u["linked"]]
    if background:
        check["background"] = background
    profiles, rows = people_pages(db, item, note, siblings)
    if rows:
        check["post_links"] = [*(check.get("post_links") or []), *rows]
    if get_settings().desk_web_search and len(pages) < MAX_PAGES:
        # More pages telling the same story (other outlets, the organization's own news page): the draft is
        # written from all of them, so it has more facts than the post alone. What was searched and what became
        # of each result is kept for the Review page ("How this draft was made").
        look = web_lookup(text, post_time, item.org_name)
        rows = {_norm_page(r["url"]): r for r in look["results"]}

        def mark(url: str, outcome: str, why: str = "", **extra) -> None:
            row = rows.get(_norm_page(url))
            if row is not None:
                row.update(outcome=outcome, why=why, **extra)

        def consider(cand, raw: RawArticle) -> None:
            """A search result the app (or Apify) read: combined when it tells the post's story."""
            if cand.published_at is None and raw.published_at is None:
                why = "No date on the page or in the search result: can't tell it's this week's story."
                mark(cand.url, "no_date", why)
                check["left_out"].append(_left(raw, why))
                return
            ok, why = check_page(raw, text, post_time, item.org_name)
            if ok:
                pages.append(raw)
                mark(cand.url, "used", "Tells the same story: combined into the draft.")
                web = {"url": raw.url, "title": (raw.title or "")[:300], "readable": True}
                check["on_web"].append(web)
                if not (check["found_on_web"] or {}).get("readable"):
                    check["found_on_web"] = web
                return
            mark(cand.url, "other_story", why)
            check["left_out"].append(_left(raw, why))

        blocked = []
        for cand in look["fits"][:WEB_TRIES]:
            if len(pages) >= MAX_PAGES:
                break
            key = _norm_page(cand.url)
            if key in seen or any(_norm_page(p.url) == key for p in pages):
                mark(cand.url, "already", "Already one of the draft's sources.")
                continue
            seen.add(key)
            found, _ = store_picks(db, [Pick(url=cand.url, title=cand.title, outlet=_host(cand.url), category="Business",
                                             published_at=cand.published_at, image_url=cand.image_url)])
            if found:
                consider(cand, found[0])
                continue
            # Many news sites block the app (technical.ly does). Unread, a page can't be double checked: it is
            # read through Apify below only when its search title and snippet carry most of the post's headline
            # ("Invest in Phoenix Energy" doesn't tell "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems").
            if relates(f"{cand.title} {cand.snippet}", _title(text), item.org_name) < UNREAD_MATCH:
                mark(cand.url, "blocked", "The site blocks the app, and its search result doesn't clearly match the post.")
                continue
            blocked.append(cand)
        # The same story on sites that block the app: read through Apify, all at once (at most APIFY_SEARCH_PAGES).
        to_read = blocked[:max(0, min(APIFY_SEARCH_PAGES, MAX_PAGES - len(pages)))]
        read: dict[str, RawArticle] = {}
        if to_read:
            got, _ = store_picks(db, [Pick(url=c.url, title=c.title, outlet=_host(c.url), category="Business",
                                           published_at=c.published_at, image_url=c.image_url) for c in to_read], via_apify=True)
            read = {r.url: r for r in got}
        for cand in blocked:
            if cand.url in read and len(pages) < MAX_PAGES:
                consider(cand, read[cand.url])
                continue
            # The draft can't use it, but the editor still gets the original story's link.
            mark(cand.url, "blocked", "The same story, but the site blocks the app: open it yourself.", same_story=True)
            web = {"url": cand.url, "title": (cand.title or "")[:300], "readable": False}
            check["on_web"].append(web)
            check["found_on_web"] = check["found_on_web"] or web
        for row in look["results"]:
            if row["outcome"] == "not_opened":
                row["why"] = ("Enough pages were already found." if len(pages) >= MAX_PAGES
                              else "Not opened: only the best matches are read.")
        check["search"] = {k: v for k, v in look.items() if k != "fits"}
    long_enough = len(text) >= MIN_POST_TEXT
    if not pages and not profiles and not long_enough:
        why = "its link has no readable article" if note.get("links") else "it has no readable link"
        raise daily_desk.DeskSkip(f"Not written: the post is too short to write a story from and {why}.")
    # Items stored before the note kept the photo have it only on the item itself.
    post = post_source(db, {**note, "image_url": note.get("image_url") or item.image_url}, item.org_name, item.title)
    # The same post on the organization's other page: one more source (and its photo, one more picture to pick).
    others = [post_source(db, n, item.org_name, _title(n["text"])) for n in siblings if n.get("text")]
    return [*pages, post, *others, *profiles], check


def post_people(item: DeskItem, note: dict) -> bool:
    """Fill note["people"] for a LinkedIn post stored before the people it names were kept: read from its public
    page (once; tried again later when LinkedIn doesn't answer). True when the note changed."""
    if "people" in note or item.channel != "linkedin":
        return False
    found = linkedin_profiles.from_public_page(note.get("url") or item.url)
    if found is None:
        return False
    note["people"] = found[:linkedin_profiles.PER_POST]
    return True


def people_pages(db: Session, item: DeskItem, note: dict, siblings: list[dict] | None = None,
                 have: list[RawArticle] | None = None, done: list[str] | None = None) -> tuple[list[RawArticle], list[dict]]:
    """The LinkedIn profiles of the people the post (and its other-page posts) names, as sources, and a row per
    person for the Review page. `note` is changed (people found, profiles' addresses) and saved on the item.
    `have` / `done` (a rewrite): profiles already among the draft's sources, or tried for it, aren't read again."""
    changed = post_people(item, note)
    people: list[dict] = []
    for p in [*(note.get("people") or []), *(q for n in siblings or [] for q in n.get("people") or [])]:
        if all(p["url"].lower() != q["url"].lower() for q in people):
            people.append(dict(p))  # a copy: the stored note mustn't change in place (the change wouldn't be saved)
    had = {(r.url or "").lower() for r in have or []} | {(u or "").lower() for u in done or []}
    people = [p for p in people if p["url"].lower() not in had and (p.get("read_url") or "").lower() not in had]
    if not people:
        if changed:
            item.extra = {**(item.extra or {}), "post": note}
        return [], []
    profiles, rows = linkedin_profiles.read(db, people, note.get("text") or item.summary or "")
    read = {p["url"]: p.get("read_url") for p in people if p.get("read_url")}
    if read:
        note["people"] = [{**p, "read_url": read.get(p["url"]) or p.get("read_url")} for p in note.get("people") or []]
    if changed or read:
        item.extra = {**(item.extra or {}), "post": note}
    return profiles, rows


def sibling_posts(item: DeskItem) -> list[dict]:
    """The same story's posts on the organization's other pages, joined to this post's item (find_match: TEDCO's
    Facebook post of its LinkedIn post). Their LinkedIn short links are opened and kept."""
    if item.channel not in PLATFORMS:
        return []
    notes, changed = [], False
    for n in (item.extra or {}).get("social_posts") or []:
        n = dict(n)
        changed = expand_links(n) or changed
        notes.append(n)
    if changed:
        item.extra = {**(item.extra or {}), "social_posts": notes}
    return notes


def with_sibling_links(note: dict, siblings: list[dict]) -> dict:
    """The post's note for reading its links, with the links its other-page posts share too (once each)."""
    if not siblings:
        return note
    links = list(dict.fromkeys([*(note.get("links") or []), *(u for n in siblings for u in n.get("links") or [])]))
    smap = {**{k: v for n in siblings for k, v in (n.get("short_map") or {}).items()}, **(note.get("short_map") or {})}
    return {**note, "links": links, "short_map": smap}


def read_links_for_draft(db: Session, article: GeneratedArticle) -> list[RawArticle]:
    """Rewrite of a Daily Desk draft: the links its post shares, or its website article's own documents (a report,
    the program's page), that aren't among the draft's sources yet are read and checked, and the ones that pass
    join the sources, so the rewrite combines them. Drafts written before links were followed get their report
    this way; each link is tried once per draft. Returns the pages added; [] for other drafts. Never fails the
    rewrite."""
    item = db.scalar(select(DeskItem).where(DeskItem.article_id == article.id).limit(1))
    if item is None:
        return []
    sc = dict((article.fact_check or {}).get("source_check") or {"left_out": [], "found_on_web": None})
    tried = [r.get("url") for r in sc.get("post_links") or []]
    check: dict = {"left_out": []}
    note = dict((item.extra or {}).get("post") or {})  # a copy: saved as a new value
    try:
        if note:
            if expand_links(note):
                item.extra = {**(item.extra or {}), "post": note}
            siblings = sibling_posts(item)
            pages, background, report = post_link_pages(db, item, with_sibling_links(note, siblings), check,
                                                        have=list(article.sources), done=tried)
            profiles, rows = people_pages(db, item, note, siblings, have=list(article.sources), done=tried)
            pages, report = [*pages, *profiles], [*report, *rows]
        else:
            page = next((s for s in article.sources if s.url == item.url), None) or next(
                (s for s in article.sources if not _is_post(s) and s.links), None)
            if page is None:
                return []
            pages, background, report = story_link_pages(db, item, page, check, have=list(article.sources), done=tried)
    except Exception as e:  # noqa: BLE001 - the rewrite goes on with the sources it has
        log.warning("Couldn't read the links of %s for draft %s: %s", item.url, article.id, e)
        db.rollback()
        return []
    for raw in pages:
        if raw not in article.sources:
            article.sources.append(raw)
    rows = [r for r in report if r["linked"]]
    if rows:
        fresh = {r["url"] for r in rows}
        sc["post_links"] = [r for r in sc.get("post_links") or [] if r.get("url") not in fresh] + rows
    if background:
        sc["background"] = list(dict.fromkeys([*(sc.get("background") or []), *background]))
    if check["left_out"]:
        sc["left_out"] = [*(sc.get("left_out") or []), *check["left_out"]]
    if rows or background or check["left_out"]:
        article.fact_check = {**(article.fact_check or {}), "source_check": sc}
    db.commit()
    return pages


POST_ONLY_NOTE = (
    "The only source is one short social media post. Everything about this news comes from the post alone: do not "
    "add quotes, numbers, names, titles or details about it that are not in the post, and do not describe what was "
    "discussed beyond the post's own words. Reach the length with general background as the LENGTH rule says."
)


COMBINE_NOTE = (
    "Several sources tell this same story. Combine them into one complete, well-written news article: lead with "
    "the news, then the details, people, numbers and what happens next. Use every relevant fact from every source, "
    "and keep each detail as the sources give it."
)

NO_PLATFORM_NOTE = (
    "Do not tell readers where the information was found: never mention LinkedIn, Facebook, social media, a "
    "post, a website, a press release, a newsletter or a news outlet, and never write \"according to\" a "
    "publication. Attribute announcements, plans and quotes to the organization or person who made them "
    "(\"TEDCO announced...\", \"said Jane Doe, chief executive of TEDCO\"). The sources are kept for the editors only."
)


REPORT_NOTE = (
    "One source is the full report, study or document this news is about. Build the story on its findings. Name "
    "the organization and its program in the headline and in the first sentence, and lead with the most important "
    "result and its figure (the headline may lead with that figure too). Do not open with a city dateline unless a "
    "source gives one. Name the report "
    "and the period it covers, then give its main figures (money, numbers of companies or people, jobs, economic "
    "impact, ratings), what the program did and whom it serves, and named examples, and close with a short "
    "paragraph about the organization or program behind it. Keep every figure exactly as the report gives it: do "
    "not round it (\"$8.7 million\", not \"close to $9 million\"). Do not give the report a release date unless a "
    "source states when it was released (the day the organization posted about it is not that date). Attribute "
    "findings and conclusions to the report (\"the report found\"), not to a person or the organization, unless a "
    "source quotes them. Naming the report itself is fine (\"the program's impact report found...\"): it is the "
    "news, not a place the facts were found."
)


def background_note(sources: list[RawArticle], background: list[str] | None) -> str | None:
    """Pages a post links to that describe the organization or program in general ("Learn more about ..."): the
    writer uses them for a short background paragraph, not as the news."""
    ids = [str(s.id) for s in sources if s.url in set(background or [])]
    if not ids:
        return None
    which = f"SOURCE {ids[0]} describes" if len(ids) == 1 else f"SOURCES {', '.join(ids)} describe"
    return (f"{which} the organization or program in general, not this news: use it only for a short background "
            "paragraph near the end.")


def _is_post(raw: RawArticle) -> bool:
    return bool(re.search(r"(linkedin|facebook)\.com/", raw.url or "")) and not linkedin_profiles.is_profile(raw.url)


PEOPLE_NOTE = (
    "{which} the public professional profile of a person the news names. The other sources are the news: lead with "
    "it, and keep everything the news says (the occasion, the organization's congratulations and what it praised). "
    "Then use the profile for who the person is, in general terms: their current role and what they do in it, the "
    "kind of work and background they have (\"a background in education\"), what their work focuses on and how they "
    "describe their approach, drawn mostly from the person's own summary of their work and told as description "
    "(\"She is particularly interested in...\"), never as something they said. Do not name other employers, "
    "clients or schools besides those in the news, give no dates, and do not list skills or software. Describe it "
    "in your own words (\"Fisher is a communications professional...\"); never quote it, never say a profile or "
    "LinkedIn was read, and leave out contact details and anything personal beyond their work and studies. Do not "
    "add how the person's work serves the organization or its mission unless a source says so, and do not close "
    "with a comment on what the news shows or highlights. The day the organization shared the news is not the day "
    "the degree, award or appointment happened. When the news and the profile disagree (a degree's name, "
    "a job title, a date), follow the news."
)

PEOPLE_BRIEF_NOTE = (
    "The news itself is one short social media post. Lead with the post's news, then who the person is from the "
    "profile. Add nothing about the news or the person that neither source says; any other length comes from general "
    "background as the LENGTH rule says."
)


def people_note(sources: list[RawArticle]) -> str | None:
    ids = [str(s.id) for s in sources if linkedin_profiles.is_profile(s.url)]
    if not ids:
        return None
    return PEOPLE_NOTE.format(which=f"SOURCE {ids[0]} is" if len(ids) == 1 else f"SOURCES {', '.join(ids)} are each")


def style_note(sources: list[RawArticle], p24: bool = False, background: list[str] | None = None) -> str | None:
    """A draft written from a post alone takes its news from the post only (the length rule fills it out with general
    background, never with invented detail about the news). A post
    with pages that tell the same story is one full article from all of them; a report among them shapes the
    story around its findings, and background pages only feed its closing paragraph. Potomac24 stories (p24) never
    name where their facts were found: the sources are listed for the editors, not in the story."""
    notes = []
    news = [s for s in sources if not linkedin_profiles.is_profile(s.url)]
    if news and all(_is_post(s) for s in news):
        notes.append(PEOPLE_BRIEF_NOTE if len(news) < len(sources) else POST_ONLY_NOTE)
    elif len(news) > 1:  # a post with its pages, or a page with the same story from other sources
        notes.append(COMBINE_NOTE)
    if any(is_document(s.text) for s in sources):
        notes.append(REPORT_NOTE)
    bg = background_note(sources, background)
    if bg:
        notes.append(bg)
    people = people_note(sources)
    if people:
        notes.append(people)
    if p24:
        notes.append(NO_PLATFORM_NOTE)
    return " ".join(notes) or None


def attached_sources(db: Session, item: DeskItem, pages: list[RawArticle] | None = None) -> tuple[list[RawArticle], list[dict]]:
    """Posts merged into a regular desk item, as extra sources: (posts that passed the checks against the item's
    page, posts left out with why). Without a readable page there is nothing to check against."""
    kept, left = [], []
    page = (pages or [None])[0]
    for n in list((item.extra or {}).get("social_posts") or []):
        if not n.get("text"):
            continue
        if page is not None:
            linked = page.url in (n.get("links") or [])
            ok, why = check_page(page, n["text"], _when(n.get("published_at")), item.org_name, linked=linked)
            if not ok:
                left.append({"url": n["url"], "title": _title(n["text"])[:300], "why": why, "own_story": release(db, n["url"], item)})
                continue
        kept.append(post_source(db, n, item.org_name, _title(n["text"])))  # the post's own headline, not the page's
    return kept, left


# ---- The run --------------------------------------------------------------------------------------------------
def _state_key(stream: str | None) -> str:
    return STATE_KEY if (stream or "p24") == "p24" else f"{STATE_KEY}_{stream}"


def state(db: Session, stream: str = "p24") -> dict | None:
    """The last run of that list's posts (its "stream" says which list it read)."""
    row = db.get(AppSetting, _state_key(stream))
    return row.value if row is not None and isinstance(row.value, dict) else None


def _set(db: Session, value: dict) -> dict:
    key = _state_key(value.get("stream"))
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    db.commit()
    return value


def begin(db: Session, platforms=PLATFORMS, date_from=None, date_to=None, org_ids=None, org_names=None, stream: str = "p24") -> dict:
    """Mark a run as started (one at a time) for the Eastern days date_from..date_to (today when not given).
    org_ids: only those organizations' pages (None: all). Raises SocialError when it can't run."""
    if not configured():
        raise SocialError("Social posts aren't set up. Add APIFY_TOKEN (a free Apify account) on the server.")
    platforms = [p for p in PLATFORMS if p in platforms]
    if not platforms:
        raise SocialError("Pick LinkedIn, Facebook or both.")
    today = daily_desk.eastern_day(daily_desk._now())
    date_from, date_to = date_from or date_to or today, date_to or date_from or today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    if date_from > today:
        raise SocialError("Those days haven't happened yet: pick today or earlier.")
    date_to = min(date_to, today)
    if (date_to - date_from).days >= MAX_SOCIAL_DAYS:
        raise SocialError(f"Pick at most {MAX_SOCIAL_DAYS} days at a time: reading posts costs Apify credit for every day.")
    page_map = pages(db, org_ids, stream)
    counts = {p: len(page_map[p]) for p in platforms}
    if not any(counts.values()):
        names = " or ".join(LABEL[p] for p in platforms)
        if org_ids is not None:
            raise SocialError(f"None of the chosen organizations has a {names} page on the list.")
        raise SocialError(f"No organization on the {'Maryland MedTech' if stream == 'medtech' else 'Potomac24'} list has a {names} page.")
    for other in ("p24", "medtech"):  # one at a time for both lists: they share the Apify account
        cur = state(db, other)
        if cur and cur.get("status") == "running" and daily_desk._now() - datetime.fromisoformat(cur["started_at"]) < STUCK_AFTER:
            raise SocialBusy("Social posts are already being read. Their drafts appear under Being written." if other == stream
                             else f"The {'Maryland MedTech' if other == 'medtech' else 'Potomac24'} posts are being read right now. Try again in a few minutes.")
    return _set(db, {
        "stream": stream,
        "status": "running", "step": "read", "platforms": platforms, "pages": counts,
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "started_at": daily_desk._now().isoformat(),
        "finished_at": None, "stats": {}, "errors": [], "error": None, "usage": None,
        "org_ids": sorted(org_ids) if org_ids is not None else None, "org_names": list(org_names or []),
    })


def run(db: Session, base_url: str | None = None, stream: str = "p24") -> dict:
    """Read the chosen days' posts, store them, start their drafts. Progress and results are kept in the state."""
    from app.services import draft_jobs

    cur = state(db, stream) or {"stream": stream}
    try:
        now = daily_desk._now()
        today = daily_desk.eastern_day(now)
        first = date.fromisoformat(cur["date_from"]) if cur.get("date_from") else today
        last = date.fromisoformat(cur["date_to"]) if cur.get("date_to") else today
        since = daily_desk.day_bounds(first)[0]
        until = None if last >= today else daily_desk.day_bounds(last)[1]
        order = usable_order(tokens_status())
        org_ids = set(cur["org_ids"]) if cur.get("org_ids") is not None else None
        posts, counts, errors = fetch_today(db, since, cur.get("platforms") or PLATFORMS, order, until, org_ids, stream)
        if errors and not posts and len(errors) == sum(1 for c in counts.values() if c):
            raise SocialError(" ".join(errors))
        cur = _set(db, {**cur, "step": "write", "pages": counts, "errors": errors})
        stats, ids = store(db, posts, now, stream)
        if stream == "medtech":  # people post greetings too: only what reads as news is written
            from app.services import medtech_news

            ids_now = list(ids)
            rows = {d.id: d for d in db.scalars(select(DeskItem).where(DeskItem.id.in_(ids_now)))}
            news = {d.id for d in medtech_news.keep_news(db, [rows[i] for i in ids_now if i in rows])}
            ids = [i for i in ids_now if i in news]
            stats["not_news"] = len(ids_now) - len(ids)
        started = 0
        for item_id in ids[:MAX_DRAFTS]:
            item = db.get(DeskItem, item_id)
            if item is None or item.status not in (*daily_desk.WRITABLE, "queued"):
                continue
            if item.article_id and db.get(GeneratedArticle, item.article_id) is not None:
                continue
            item.status, item.error = "writing", None
            db.commit()
            draft_jobs.create(db, {"desk_item_id": item.id, "items": [{"title": item.title, "url": item.url}], "base_url": base_url},
                              title=item.title)
            started += 1
        stats.update(writing=started, left=max(0, len(ids) - started))
        if not daily_desk.auto_news_enabled(db):
            daily_desk.park_queued(db, stream)  # the rest are listed with Write draft, not left waiting for a run
        return _set(db, {**cur, "status": "done", "step": None, "finished_at": daily_desk._now().isoformat(),
                         "stats": stats, "usage": summary(tokens_status())})
    except Exception as e:  # noqa: BLE001 - reported on the page
        log.exception("Social posts run failed")
        db.rollback()
        msg = str(e) if isinstance(e, SocialError) else daily_desk.friendly_error(e)
        return _set(db, {**cur, "status": "failed", "step": None, "finished_at": daily_desk._now().isoformat(),
                         "error": msg, "usage": summary(tokens_status()) if configured() else None})
