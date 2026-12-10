"""Social posts: the chosen days' (today by default) LinkedIn and Facebook posts from the Potomac24 list, read through Apify on demand.

An editor presses "Get social posts" on the Review queue. Then:

1. Apify store actors read the list's LinkedIn and Facebook pages, asking only for posts published on the
   chosen days (Eastern time), so only those posts are paid for. One run per platform; `maxTotalChargeUsd` caps its cost.
2. Each post's links are collected. Links LinkedIn shortened (lnkd.in) are not followed: LinkedIn's robots.txt
   forbids automated access and the app honours robots.txt everywhere. Facebook's actor already returns the real
   addresses.
3. A post about something the desk already has (the same link, or the same headline from the website scan or
   news mentions) is merged into that item, so one story is written from both. Otherwise it becomes a new
   desk item.
4. Drafts are started for today's new items, like "Refresh news": the linked article (when readable) and the
   post itself are the sources.
"""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting, DeskItem, GeneratedArticle, RawArticle, as_utc
from app.services import daily_desk
from app.services import potomac24_list as p24
from app.services.extract import content_hash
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
MAX_DRAFTS = 30
MAX_POSTS_PER_PAGE = 40  # per page and run, when reading back over earlier days
MAX_SOCIAL_DAYS = 7  # the longest range one press reads (cost)
LINKS_PER_POST = 2  # linked pages tried per post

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


def pages(db: Session) -> dict[str, list[dict]]:
    """The list's LinkedIn and Facebook pages Apify can read, with the organization each belongs to."""
    out: dict[str, list[dict]] = {p: [] for p in PLATFORMS}
    for org in p24.load(db).get("organizations") or []:
        if (org.get("group") or "core") != "core":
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


def run_actor(http: httpx.Client, actor: str, payload: dict, max_items: int) -> list[dict]:
    """Start an actor, wait for it, return its dataset items. Raises SocialError."""
    s = get_settings()
    try:
        r = http.post(
            f"{APIFY}/acts/{actor}/runs",
            params={"maxItems": max_items, "maxTotalChargeUsd": s.apify_max_charge_usd},
            json=payload,
        )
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


def _links(text: str, extra: list[str]) -> tuple[list[str], list[str]]:
    """(article links we may read, shortened LinkedIn links we may not), in order, without repeats."""
    readable, short = [], []
    for raw in [*extra, *_URL.findall(text or "")]:
        url = html.unescape(raw).rstrip(".,;:!?…")
        if not url.lower().startswith("http"):
            continue
        if _host(url) == "lnkd.in":
            if url not in short:
                short.append(url)
        elif not _is_social(url) and url not in readable:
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


def _first_image(*candidates) -> str | None:
    for c in candidates:
        if isinstance(c, str) and c.startswith("http"):
            return c
        if isinstance(c, dict):
            for k in ("url", "uri", "src", "image", "thumbnail"):
                v = c.get(k)
                if isinstance(v, str) and v.startswith("http"):
                    return v
                if isinstance(v, dict) and isinstance(v.get("uri") or v.get("url"), str):
                    return v.get("uri") or v.get("url")
            photo = c.get("photo_image")
            if isinstance(photo, dict) and isinstance(photo.get("uri"), str):
                return photo["uri"]
    return None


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
        "links": readable, "short_links": short,
    }


def _li_org(item: dict, author: dict, page_list: list[dict]) -> dict:
    by_slug = {_li_slug(p["url"]): p for p in page_list if _li_slug(p["url"])}
    for key in ("query", "inputUrl", "targetUrl", "input"):
        v = item.get(key)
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
            extra.append(ref.get("external_url") or (ref.get("web_link") or {}).get("url") or "")
    readable, short = _links(text, [u for u in extra if u])
    return {
        "platform": "facebook", "url": url, "text": text, "published_at": when,
        "author": name or (org or {}).get("org_name") or "Facebook",
        "org_id": (org or {}).get("org_id"), "org_name": (org or {}).get("org_name") or name or "Facebook",
        "image_url": _first_image(*(item.get("media") or [])), "links": readable, "short_links": short,
    }


def fetch_today(db: Session, since: datetime, platforms=PLATFORMS, order: list[str] | None = None,
                until: datetime | None = None) -> tuple[list[dict], dict, list[str]]:
    """Posts published in [since, until) from the chosen platforms (until: now when None). Returns (posts, pages
    read per platform, errors). One platform failing doesn't stop the other. `order`: the Apify tokens to try."""
    s = get_settings()
    page_map = pages(db)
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


def same_story(item_title: str, post_text: str) -> bool:
    """The post talks about the item: most of the item headline's meaningful words are in the post's opening."""
    head = _words(item_title)
    if len(head) < 3:
        return False
    return len(head & _words(post_text[:600])) / len(head) >= 0.6


def find_match(db: Session, post: dict, now: datetime) -> DeskItem | None:
    """A desk item that is the same story: one of the post's links, or the same headline from the same organization."""
    if post["links"]:
        hit = db.scalar(select(DeskItem).where(DeskItem.url.in_(post["links"]), DeskItem.status != "duplicate"))
        if hit is not None:
            return hit
    q = select(DeskItem).where(
        DeskItem.found_at >= now - MATCH_WINDOW, DeskItem.status != "duplicate",
        DeskItem.channel.notin_(PLATFORMS),
    )
    if post["org_id"]:
        q = q.where(DeskItem.org_id == post["org_id"])
    for cand in db.scalars(q):
        if same_story(cand.title, post["text"]):
            return cand
    return None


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
        if same_story(title, note.get("text") or cand.summary or ""):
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
    }


def store(db: Session, posts: list[dict], now: datetime) -> tuple[dict, list[int]]:
    """Add each post not seen before. Returns (counts, ids of the desk items to write now)."""
    stats = {"posts": len(posts), "new": 0, "merged": 0, "seen": 0, "short": 0}
    to_write: list[int] = []
    for post in sorted(posts, key=lambda p: p["published_at"]):
        url = post["url"][:1500]
        if db.scalar(select(DeskItem.id).where(DeskItem.url == url)) is not None:
            stats["seen"] += 1
            continue
        note = _post_note(post)
        match = find_match(db, post, now)
        base = dict(
            url=url, title=_title(post["text"])[:800], summary=post["text"][:1000], org_id=post["org_id"],
            org_name=(post["org_name"] or LABEL[post["platform"]])[:300], channel=post["platform"],
            published_at=post["published_at"], image_url=(post["image_url"] or None) and post["image_url"][:1500],
            attempts=0, found_at=now,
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
            if match.status in daily_desk.WRITABLE and match.article_id is None:
                to_write.append(match.id)
            continue
        writable = bool(post["links"]) or len(post["text"]) >= MIN_POST_TEXT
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
    lines = [f"{note.get('author') or org_name} posted on {LABEL.get(note.get('platform'), 'social media')}{day}:", "", note["text"]]
    if note.get("short_links"):
        lines += ["", "Links in the post: " + ", ".join(note["short_links"])]
    return "\n".join(lines)


def post_source(db: Session, note: dict, org_name: str, title: str) -> RawArticle:
    """The post itself as a source article (credited to the organization's page). The post's own photo goes
    with it, so the draft shows the real picture (and the AI picture is remade from it) instead of a drawing."""
    text = _post_text(note, org_name)
    image = note.get("image_url") or None
    existing = db.scalar(select(RawArticle).where(RawArticle.url == note["url"]))
    if existing is not None:
        existing.text, existing.content_hash, existing.status = text, content_hash(text), "picked"
        existing.image_url = existing.image_url or image
        return existing
    outlet = f"{org_name} on {LABEL.get(note.get('platform'), 'social media')}"
    src = _source_for(db, Pick(url=note["url"], title=title, outlet=outlet, category="Business"))
    raw = RawArticle(
        source_id=src.id, url=note["url"], title=title[:800], published_at=_when(note.get("published_at")),
        feed_summary=note["text"][:1000], text=text, image_url=image, content_hash=content_hash(text), status="picked",
    )
    raw.source = src
    db.add(raw)
    db.flush()
    return raw


def linked_source(db: Session, links: list[str], title: str, tries: int = LINKS_PER_POST) -> RawArticle | None:
    """The first linked page with readable article text."""
    for link in links[:tries]:
        found, _ = store_picks(db, [Pick(url=link, title=title, outlet=_host(link) or "Linked page", category="Business")])
        if found:
            return found[0]
    return None


def sources_for_post_item(db: Session, item: DeskItem) -> list[RawArticle]:
    """A desk item made from a post: its linked article (when readable) and the post. Raises DeskSkip."""
    note = (item.extra or {}).get("post") or {}
    # Website news found later for the same story comes first: it's the organization's own account.
    joined = [w["url"] for w in (item.extra or {}).get("websites") or [] if w.get("url")]
    links = list(dict.fromkeys(joined + (note.get("links") or [])))
    article = linked_source(db, links, item.title, tries=LINKS_PER_POST + len(joined))
    long_enough = len(note.get("text") or "") >= MIN_POST_TEXT
    if article is None and not long_enough:
        why = "its link has no readable article" if note.get("links") else "it has no readable link"
        raise daily_desk.DeskSkip(f"Not written: the post is too short to write a story from and {why}.")
    sources = [article] if article else []
    # Items stored before the note kept the photo have it only on the item itself.
    sources.append(post_source(db, {**note, "image_url": note.get("image_url") or item.image_url}, item.org_name, item.title))
    return sources


POST_ONLY_NOTE = (
    "The only source is one short social media post. Write a short news brief (about 120-250 words) that uses "
    "only what the post says. Do not add quotes, numbers, names, titles, background or details that are not in "
    "the post, and do not describe what was discussed beyond the post's own words."
)


def style_note(sources: list[RawArticle]) -> str | None:
    """Drafts written from posts alone are briefs: a short post must not be padded with invented detail."""
    if sources and all(re.search(r"(linkedin|facebook)\.com/", s.url or "") for s in sources):
        return POST_ONLY_NOTE
    return None


def attached_sources(db: Session, item: DeskItem) -> list[RawArticle]:
    """Posts merged into a regular desk item, as extra sources."""
    return [post_source(db, n, item.org_name, item.title) for n in (item.extra or {}).get("social_posts") or [] if n.get("text")]


# ---- The run --------------------------------------------------------------------------------------------------
def state(db: Session) -> dict | None:
    row = db.get(AppSetting, STATE_KEY)
    return row.value if row is not None and isinstance(row.value, dict) else None


def _set(db: Session, value: dict) -> dict:
    row = db.get(AppSetting, STATE_KEY)
    if row is None:
        db.add(AppSetting(key=STATE_KEY, value=value))
    else:
        row.value = value
    db.commit()
    return value


def begin(db: Session, platforms=PLATFORMS, date_from=None, date_to=None) -> dict:
    """Mark a run as started (one at a time) for the Eastern days date_from..date_to (today when not given).
    Raises SocialError when it can't run."""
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
    page_map = pages(db)
    counts = {p: len(page_map[p]) for p in platforms}
    if not any(counts.values()):
        names = " or ".join(LABEL[p] for p in platforms)
        raise SocialError(f"No organization on the Potomac24 list has a {names} page.")
    cur = state(db)
    if cur and cur.get("status") == "running" and daily_desk._now() - datetime.fromisoformat(cur["started_at"]) < STUCK_AFTER:
        raise SocialBusy("Social posts are already being read. Their drafts appear under Being written.")
    return _set(db, {
        "status": "running", "step": "read", "platforms": platforms, "pages": counts,
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "started_at": daily_desk._now().isoformat(),
        "finished_at": None, "stats": {}, "errors": [], "error": None, "usage": None,
    })


def run(db: Session, base_url: str | None = None) -> dict:
    """Read the chosen days' posts, store them, start their drafts. Progress and results are kept in the state."""
    from app.services import draft_jobs

    cur = state(db) or {}
    try:
        now = daily_desk._now()
        today = daily_desk.eastern_day(now)
        first = date.fromisoformat(cur["date_from"]) if cur.get("date_from") else today
        last = date.fromisoformat(cur["date_to"]) if cur.get("date_to") else today
        since = daily_desk.day_bounds(first)[0]
        until = None if last >= today else daily_desk.day_bounds(last)[1]
        order = usable_order(tokens_status())
        posts, counts, errors = fetch_today(db, since, cur.get("platforms") or PLATFORMS, order, until)
        if errors and not posts and len(errors) == sum(1 for c in counts.values() if c):
            raise SocialError(" ".join(errors))
        cur = _set(db, {**cur, "step": "write", "pages": counts, "errors": errors})
        stats, ids = store(db, posts, now)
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
        return _set(db, {**cur, "status": "done", "step": None, "finished_at": daily_desk._now().isoformat(),
                         "stats": stats, "usage": summary(tokens_status())})
    except Exception as e:  # noqa: BLE001 - reported on the page
        log.exception("Social posts run failed")
        db.rollback()
        msg = str(e) if isinstance(e, SocialError) else daily_desk.friendly_error(e)
        return _set(db, {**cur, "status": "failed", "step": None, "finished_at": daily_desk._now().isoformat(),
                         "error": msg, "usage": summary(tokens_status()) if configured() else None})
