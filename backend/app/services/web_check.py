"""Find a story on the web and compare, without AI.

Search the story's headline with the web search providers (services/websearch.py), open the top pages, and for
each say whether it is the same story:
  - words: share of the headline's meaningful words found in the page (same story ~0.7, same organization's
    other news ~0.25), not counting the organization's own name;
  - date: published within a few days of the story (an older page about the same company is another story);
  - numbers: the headline's numbers ($13.25M, 40%, 120 jobs) are in the page.
Then the draft's numbers and names are looked for in its own sources and in the pages that tell the same story:
one that is in neither is worth a second look before publishing.

This is a helper for the editor, not a verdict: pages that block automated readers can't be opened, and word
overlap can't always tell two announcements by the same company apart.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from app.config import get_settings
from app.models import as_utc
from app.services import websearch

log = logging.getLogger(__name__)

DATE_WINDOW = timedelta(days=4)  # a page further from the story's date than this is another story
SAME_WORDS = 0.6  # share of the headline's words a page needs to be the same story
MAYBE_WORDS = 0.45
READERS = 3  # pages opened at the same time (each site still gets polite_get's delay)
APIFY_PAGES = 8  # opened pages that refused the app but look like the same story: all read through Apify (one run)

_NUM = re.compile(r"\$?\d[\d,]*(?:\.\d+)?\s*(?:million|billion|thousand|percent|[mbk]\b|%)?", re.I)
_NAME = re.compile(r"\b(?:[A-Z][a-z]+|[A-Z]{2,})(?:[ -](?:of |for |and |the |de )?(?:[A-Z][a-z]+|[A-Z]{2,}))+\b")
_SKIP_NAMES = {"The", "This", "That", "In", "On", "At", "For", "And", "But", "A", "An"}


# ---- small helpers ----------------------------------------------------------------------------------------
def numbers(text: str | None) -> set[str]:
    """Amounts, percentages and counts written one way: "$13.25 million" and "13.25M" are both "13.25m". Years,
    single digits and dates' day numbers are left out."""
    out = set()
    for raw in _NUM.findall(text or ""):
        n = re.sub(r"[\s,$]", "", raw.lower())
        n = (n.replace("million", "m").replace("billion", "b").replace("thousand", "k").replace("percent", "%"))
        n = re.sub(r"\.0+(?=[mbk%]?$)", "", n)
        bare = re.sub(r"[mbk%]$", "", n)
        if not bare or re.fullmatch(r"(19|20)\d\d", n) or (bare == n and len(bare) < 2):
            continue
        out.add(n)
    return out


def names(text: str | None, limit: int = 15) -> list[str]:
    """Names of people, companies and places: runs of two or more capitalized words."""
    seen: dict[str, None] = {}
    for m in _NAME.finditer(text or ""):
        name = m.group(0).strip()
        first = name.split()[0]
        if first in _SKIP_NAMES:
            name = name[len(first):].strip()
        if len(name.split()) >= 2 and name not in seen:
            seen[name] = None
        if len(seen) >= limit:
            break
    return list(seen)


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _close(a: datetime | None, b: datetime | None) -> bool:
    if a is None or b is None:
        return True  # undated pages aren't ruled out
    return abs(as_utc(a) - as_utc(b)) <= DATE_WINDOW


def _in(text: str, needle: str) -> bool:
    return needle.casefold() in text.casefold()


# ---- one page -----------------------------------------------------------------------------------------------
def judge(page_title: str, page_text: str, page_date: datetime | None, headline: str, when: datetime | None,
          org_name: str | None) -> dict:
    """Same story or not, from words, date and numbers: {"verdict": same|maybe|different, "words", "date_ok",
    "numbers_found", "numbers_missing", "why"}."""
    from app.services.social_posts import relates

    body = f"{page_title}\n{page_text}"
    words = relates(body, headline, org_name)
    date_ok = _close(page_date, when)
    want = numbers(headline)
    have = numbers(body)
    found, missing = sorted(want & have), sorted(want - have)
    nums_ok = not want or bool(found)
    if not date_ok:
        verdict = "different"
        why = f"Published {as_utc(page_date):%B %d, %Y}, more than {DATE_WINDOW.days} days from the story."
    elif words >= SAME_WORDS and nums_ok:
        verdict = "same"
        why = f"{round(words * 100)}% of the headline's words are in the page" + (", and its numbers too." if found else ".")
    elif words >= MAYBE_WORDS:
        verdict = "maybe"
        why = (f"{round(words * 100)}% of the headline's words are in the page"
               + (f", but not {', '.join(missing)}." if missing else ": maybe the same story, check it."))
    else:
        verdict = "different"
        why = f"Only {round(words * 100)}% of the headline's words are in the page: likely another story."
    return {"verdict": verdict, "words": round(words, 2), "date_ok": date_ok,
            "numbers_found": found, "numbers_missing": missing, "why": why}


def _read(url: str) -> tuple:
    """(title, text, date, error, image) of a page; error says why it couldn't be read, image is its main photo."""
    from app.services.extract import fetch_and_extract
    from app.services.fetch.http import Blocked, client

    try:
        with client() as http:
            ex = fetch_and_extract(url, http)
    except Blocked:
        return "", "", None, "The site asks programs not to read this page."
    except Exception as e:  # noqa: BLE001 - one unreadable page never stops the check
        code = getattr(getattr(e, "response", None), "status_code", None)
        return "", "", None, (f"The site refused us (HTTP {code})." if code else f"Couldn't open it ({type(e).__name__}).")
    if ex is None:
        return "", "", None, "No article text on the page (paywall, video or a short page).", None
    return ex.title or "", ex.text, ex.published_at, None, ex.image_url


def _apify_retry(pages: list[tuple], judge_by: str, when: datetime | None, org_name: str | None) -> list[tuple]:
    """Pages that refused the app (bot blocks, robots.txt) but whose search result looks like the same story are
    read through Apify instead (at most APIFY_PAGES, in one go: fetch/apify_reader.py). Apify keeps them for half
    an hour, so storing one as a draft source afterwards doesn't pay again."""
    from app.services.fetch import apify_reader

    retry = [h for h, got in pages if got[3] and judge(h.title, h.snippet, h.published_at, judge_by, when,
                                                       org_name)["verdict"] in ("same", "maybe")][:APIFY_PAGES]
    if not retry or not apify_reader.configured():
        return pages
    read, _ = apify_reader.read([h.url for h in retry])
    return [(h, (ex.title or "", ex.text, ex.published_at, None, ex.image_url) if (ex := read.get(h.url)) else got)
            for h, got in pages]


# ---- the whole check ----------------------------------------------------------------------------------------
def check(headline: str, when: datetime | None = None, org_name: str | None = None, draft_text: str = "",
          source_texts: list[str] | None = None, own_urls: list[str] | None = None, query: str | None = None,
          providers: list[str] | None = None, extra_hits: list[websearch.Hit] | None = None,
          pages: int | None = None, judge_by: str | None = None) -> dict:
    """Search `headline` (or the editor's own `query`, with only the chosen `providers`), open the top results and
    judge each against the headline; then look for the draft's numbers and names in its sources and in the pages
    that tell the same story. `extra_hits` (results of an earlier search, e.g. the editor's Google search) join
    the new ones; `pages` is how many are opened (default WEB_CHECK_PAGES); `judge_by` is the text pages are
    judged against instead of the headline (a fuller one when the headline is too short). Nothing is saved here."""
    from app.services.social_posts import _is_social, is_article_link, search_query

    s = get_settings()
    query = " ".join((query or "").split()) or search_query(headline) or headline
    judge_by = judge_by or headline
    found = websearch.search(query, providers)
    own = {websearch.norm_url(u) for u in own_urls or [] if u}
    out: dict = {
        "query": query,
        "custom": bool(providers) or None,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "providers": found["used"],
        "errors": found["errors"],
        "pages": [],
        "same": 0,
        "claims": [],
    }
    seen = {websearch.norm_url(h.url) for h in found["hits"]}
    for h in extra_hits or []:
        key = websearch.norm_url(h.url)
        if key and key not in seen:
            seen.add(key)
            found["hits"].append(h)
            found["used"] = list(dict.fromkeys([*found["used"], *h.providers]))
    out["providers"] = found["used"]
    hits = [h for h in found["hits"] if not _is_social(h.url) and is_article_link(h.url)]
    if not found["used"]:
        out["note"] = "No web search is switched on. Turn one on in .env (see docs/potomac24/SEARXNG_SETUP.md)."
        return out

    # Pages whose headline shares the most words with ours are opened first; the rest are listed unopened.
    from app.services.social_posts import relates

    def first_look(h: websearch.Hit) -> float:
        return relates(f"{h.title} {h.snippet}", judge_by, org_name)

    ranked = sorted(hits, key=first_look, reverse=True)
    to_open = [h for h in ranked if websearch.norm_url(h.url) not in own][: pages or s.web_check_pages]
    with ThreadPoolExecutor(max_workers=READERS) as pool:
        pages = list(pool.map(lambda h: (h, _read(h.url)), to_open))
    pages = _apify_retry(pages, judge_by, when, org_name)

    same_texts: list[str] = []
    for h, got in pages:
        title, text, date, err = got[:4]
        image = got[4] if len(got) > 4 else None
        row = {"url": h.url, "title": title or h.title, "outlet": h.source or _host(h.url), "providers": h.providers,
               "published_at": (date or h.published_at).isoformat() if (date or h.published_at) else None,
               "image_url": image or h.image_url}
        if err:
            # Judged from the search result's own title and snippet: a hint only.
            hint = judge(h.title, h.snippet, h.published_at, judge_by, when, org_name)
            row.update(verdict="unreadable", hint=hint["verdict"], why=err, words=hint["words"])
        else:
            row.update(judge(title or h.title, text, date or h.published_at, judge_by, when, org_name))
            if row["verdict"] == "same":
                same_texts.append(f"{title}\n{text}")
        out["pages"].append(row)
    out["same"] = sum(1 for p in out["pages"] if p["verdict"] == "same")
    out["own_found"] = any(websearch.norm_url(h.url) in own for h in hits)
    out["not_opened"] = [{"url": h.url, "title": h.title, "outlet": h.source or _host(h.url),
                          "published_at": h.published_at.isoformat() if h.published_at else None}
                         for h in ranked if h not in to_open and websearch.norm_url(h.url) not in own][:6]

    if draft_text:
        out["claims"] = claims(draft_text, source_texts or [], same_texts)
    out["summary"] = summary(out)
    return out


# Other outlets often illustrate a story with a stock picture: not a real picture of it (the client refuses those).
STOCK_PHOTO = re.compile(r"adobestock|shutterstock|gettyimages|istockphoto|\bistock|depositphotos|dreamstime|123rf|alamy|"
                         r"stock[-_]?photo|bigstock|pexels|unsplash|pixabay", re.I)


def coverage_photos(res: dict, known: set[str] | None = None) -> list[dict]:
    """Photos of the pages that tell the same story (or maybe do, or that couldn't be read but whose search result
    looks like it): the story's real pictures from other outlets. Rights unknown until the editor confirms them."""
    from app.services.images import source_candidate

    out, seen = [], set(known or ())
    for p in res.get("pages") or []:
        img = p.get("image_url")
        same = p["verdict"] in ("same", "maybe") or (p["verdict"] == "unreadable" and p.get("hint") in ("same", "maybe"))
        if not img or not same or img in seen or STOCK_PHOTO.search(img):
            continue
        seen.add(img)
        c = source_candidate(img, p.get("outlet"), p["url"])
        c.update(provider="coverage", coverage_verdict=p["verdict"] if p["verdict"] != "unreadable" else p.get("hint"))
        out.append(c)
    return out


def claims(draft_text: str, source_texts: list[str], web_texts: list[str]) -> list[dict]:
    """Each number and name in the draft: is it in its own sources, and in how many web pages of the same story?"""
    src = "\n".join(source_texts)
    src_nums = numbers(src)
    web_nums = [numbers(t) for t in web_texts]
    rows = []
    for n in sorted(numbers(draft_text)):
        rows.append({"kind": "number", "text": n, "in_sources": n in src_nums, "on_web": sum(n in w for w in web_nums)})
    for name in names(draft_text):
        rows.append({"kind": "name", "text": name, "in_sources": _in(src, name), "on_web": sum(_in(t, name) for t in web_texts)})
    return rows


def summary(res: dict) -> str:
    same, pages = res["same"], res["pages"]
    unread = sum(1 for p in pages if p["verdict"] == "unreadable")
    if not pages:
        if res["errors"] and len(res["errors"]) == len(res["providers"]):
            return "Every web search failed. See the errors below."
        return "No other news pages found for this headline."
    parts = [f"{same} of {len(pages)} pages opened tell the same story" if same else
             f"None of the {len(pages)} pages opened is clearly the same story"]
    if unread:
        parts.append(f"{unread} couldn't be read")
    lonely = [c["text"] for c in res.get("claims") or [] if not c["in_sources"] and not c["on_web"]]
    if lonely:
        parts.append(f"check these, found in no source or page: {', '.join(lonely[:6])}")
    return "; ".join(parts) + "."


def check_article(db, a, query: str | None = None, providers: list[str] | None = None,
                  extra_hits: list[websearch.Hit] | None = None, pages: int | None = None, strict: bool = False) -> dict:
    """The web check of a draft: searches its sources' own headline (ours is rewritten), dated like its sources,
    or the editor's own words. Pages are judged against that headline either way."""
    from sqlalchemy import select

    from app.models import DeskItem
    real = [s for s in a.sources if s.url and s.url.startswith("http")]  # not our own cards, records or transcripts
    dated = sorted((s for s in real if s.published_at), key=lambda s: as_utc(s.published_at), reverse=True)
    titled = [s for s in dated + real if (s.title or "").strip()]
    headline = (titled[0].title if titled else None) or a.headline
    when = as_utc(dated[0].published_at) if dated else as_utc(a.created_at)
    org = db.scalar(select(DeskItem.org_name).where(DeskItem.article_id == a.id).limit(1))
    judge_by = None
    if strict:
        lead = next((s.text for s in titled if s.title == headline and s.text), "") or (real[0].text if real and real[0].text else "")
        judge_by = fuller_headline(headline, org, lead)
    res = check(headline, when, org, draft_text=f"{a.headline}\n{a.dek or ''}\n{a.body_text}",
                source_texts=[f"{s.title or ''}\n{s.text or ''}" for s in a.sources], own_urls=[s.url for s in real],
                query=query, providers=providers, extra_hits=extra_hits, pages=pages, judge_by=judge_by)
    res["headline"] = headline
    return res


# ---- the same story from other sources: for a new draft and for a rewrite ------------------------------------
REWRITE_OPEN = 8  # result pages opened when a draft or a rewrite reads the web
REWRITE_ADD = 4  # same-story pages at most added to the draft's sources


def fuller_headline(headline: str, org_name: str | None, lead: str | None) -> str | None:
    """A headline of a few words matches any page (relates() can't judge under 4 words): then pages are judged
    against the headline and its source's opening lines, the way a post's opening is judged. None: the headline
    is enough."""
    from app.services.social_posts import _words

    if len(_words(headline or "") - _words(org_name or "")) >= 6 or not (lead or "").strip():
        return None
    return f"{headline}. {' '.join(lead.split())}"[:300]


def same_pages(res: dict, own_urls) -> list[dict]:
    """The opened pages that tell the same story and aren't sources yet, best first, at most REWRITE_ADD. Only
    "same": a "maybe" could be another story, and a wrong page would put wrong facts in the story."""
    own = {websearch.norm_url(u) for u in own_urls if u}
    same = [p for p in res["pages"] if p["verdict"] == "same" and websearch.norm_url(p["url"]) not in own]
    same.sort(key=lambda p: p.get("words") or 0, reverse=True)
    return same[:REWRITE_ADD]


def read_pages(db, pages: list[dict]) -> tuple[list, list[dict]]:
    """Read and store the chosen pages as articles: (stored articles, [{"url", "title", "why"}] not readable)."""
    from app.services.picked import Pick, store_picks

    got, failed = [], []
    for p in pages:
        found, skipped = store_picks(db, [Pick(url=p["url"], title=(p.get("title") or "").strip(),
                                               outlet=_host(p["url"]) or "Web page", category="Business")], via_apify=True)
        if found:
            got.append(found[0])
        else:
            failed.append({"url": p["url"], "title": p.get("title"), "why": skipped[0].reason if skipped else "no article text"})
    return got, failed


def coverage(headline: str, when: datetime | None, org_name: str | None, sources: list) -> dict:
    """A new draft's story on the web (every search that is on, Google through Apify included): opens up to
    REWRITE_OPEN result pages and judges each. "to_add": the same-story pages to write from as well."""
    real = [s for s in sources if (s.url or "").startswith("http")]
    lead = next((s.text for s in real if s.text and s.title == headline), "") or next((s.text for s in real if s.text), "")
    res = check(headline, when, org_name, own_urls=[s.url for s in real], pages=REWRITE_OPEN,
                judge_by=fuller_headline(headline, org_name, lead))
    res["headline"] = headline
    res["to_add"] = same_pages(res, [s.url for s in real])
    return res


def saved_google_hits(a) -> list[websearch.Hit]:
    """The results of the editor's last Google search (Review > Google top news), as search hits."""
    out = []
    for r in ((a.fact_check or {}).get("google") or {}).get("results") or []:
        if isinstance(r, dict) and r.get("url"):
            out.append(websearch.Hit(url=r["url"], title=r.get("title") or "", snippet=r.get("snippet") or "",
                                     published_at=websearch._date(r.get("published_at")), source=r.get("outlet"),
                                     providers=["apify_google"]))
    return out


def for_rewrite(db, a) -> dict:
    """Search the draft's story on the web with every search that is on (Google through Apify included), open the
    top pages and judge each. A Google search the editor already ran on the Review page is used instead of a new
    one (no extra minute or credit). Returns the web check, with "to_add": the pages that tell the same story and
    aren't sources yet (best first, at most REWRITE_ADD). Only "same" pages: a "maybe" could be another story,
    and a wrong page would put wrong facts in the story."""
    saved = saved_google_hits(a)
    providers = None
    if saved:
        providers = [p for p in websearch.order() if p != "apify_google" and websearch.configured(p)] or None
    res = check_article(db, a, providers=providers, extra_hits=saved, pages=REWRITE_OPEN, strict=True)
    res["to_add"] = same_pages(res, [s.url for s in a.sources])
    res["google_reused"] = bool(saved)
    res["custom"] = None
    return res
