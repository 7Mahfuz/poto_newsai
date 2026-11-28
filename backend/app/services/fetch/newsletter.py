"""Newsletters and press emails from a dedicated mailbox, read over IMAP.

Sites that refuse automated requests (TEDCO, UMBC, Johns Hopkins, ...) still email their news to anyone who
subscribes. Potomac24 subscribes one mailbox (NEWSLETTER_IMAP_*) to those lists; each organization's feed is
"emails from these senders". The email's own text travels with the item, so a story can be written from it
even when the linked page can't be read.

The mailbox is opened read-only (nothing is marked read or deleted) and recent messages are cached for a few
minutes, so scanning many organizations costs one IMAP session.
"""

from __future__ import annotations

import email
import hashlib
import imaplib
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import Message
from email.policy import default as default_policy
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.config import get_settings
from app.services.fetch.rss import FeedItem

LOOKBACK_DAYS = 30
MAX_MESSAGES = 300  # newest messages considered per mailbox read
CACHE_SECONDS = 300
MAX_TEXT = 20000
_SKIP_LINK = re.compile(r"unsubscribe|preferences|optout|opt-out|manage|privacy|mailto:|view.?in.?browser|forward", re.I)
_SKIP_IMG = re.compile(r"pixel|track|open\.|beacon|spacer|logo|icon|facebook|twitter|linkedin|instagram|youtube", re.I)

_cache: dict[str, object] = {"at": 0.0, "messages": []}
_lock = threading.Lock()


class NewsletterError(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.newsletter_imap_host and s.newsletter_imap_user and s.newsletter_imap_password)


def senders_from(spec: str | None, url: str) -> list[str]:
    """Sender addresses or domains to match: the configured list, or the feed URL's domain."""
    items = [p.strip().lower() for p in re.split(r"[,\s;]+", spec or "") if p.strip()]
    if not items:
        host = (urlparse(url).hostname or "").lower()
        items = [host[4:] if host.startswith("www.") else host]
    return [i for i in items if i]


def sender_matches(address: str, senders: list[str]) -> bool:
    address = address.lower()
    domain = address.rsplit("@", 1)[-1]
    for s in senders:
        if "@" in s:
            if address == s:
                return True
        elif domain == s or domain.endswith("." + s):
            return True
    return False


def _recent_messages() -> list[Message]:
    with _lock:
        if time.monotonic() - float(_cache["at"]) < CACHE_SECONDS:
            return list(_cache["messages"])  # type: ignore[arg-type]
        s = get_settings()
        since = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).strftime("%d-%b-%Y")
        try:
            conn = imaplib.IMAP4_SSL(s.newsletter_imap_host, s.newsletter_imap_port, timeout=30)
        except OSError as e:
            raise NewsletterError(f"Couldn't reach the mail server {s.newsletter_imap_host}: {e}") from e
        try:
            try:
                conn.login(s.newsletter_imap_user, s.newsletter_imap_password)
            except imaplib.IMAP4.error as e:
                raise NewsletterError("The mail server refused the login. Check NEWSLETTER_IMAP_USER and _PASSWORD.") from e
            status, _ = conn.select(s.newsletter_imap_folder, readonly=True)
            if status != "OK":
                raise NewsletterError(f'The mailbox has no folder named "{s.newsletter_imap_folder}".')
            _, data = conn.search(None, "SINCE", since)
            ids = (data[0] or b"").split()[-MAX_MESSAGES:]
            messages = []
            for mid in reversed(ids):  # newest first
                _, parts = conn.fetch(mid, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw:
                    messages.append(email.message_from_bytes(raw, policy=default_policy))
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                pass
        _cache.update(at=time.monotonic(), messages=messages)
        return list(messages)


def reset_cache() -> None:
    with _lock:
        _cache.update(at=0.0, messages=[])


def _bodies(msg: Message) -> tuple[str | None, str | None]:
    plain = html = None
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            content = part.get_content()
        except Exception:  # noqa: BLE001 - odd charsets
            continue
        if part.get_content_type() == "text/plain" and plain is None:
            plain = content
        elif part.get_content_type() == "text/html" and html is None:
            html = content
    return plain, html


def to_item(msg: Message, senders: list[str], fallback_url: str) -> FeedItem:
    plain, html = _bodies(msg)
    soup = BeautifulSoup(html, "html.parser") if html else None
    if soup is not None:
        for t in soup(["style", "script", "head"]):
            t.decompose()
    text = (plain or (soup.get_text("\n") if soup else "") or "").strip()
    text = re.sub(r"\n\s*\n+", "\n\n", text)[:MAX_TEXT]

    link = image = None
    if soup is not None:
        domains = [s.rsplit("@", 1)[-1] for s in senders]
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            p = urlparse(href)
            host = (p.hostname or "").lower()
            own_site = any(host == d or host.endswith("." + d) for d in domains)
            if href.startswith("http") and own_site and p.path not in ("", "/") and not _SKIP_LINK.search(f"{href} {a.get_text(' ')}"):
                link = href  # the organization's own page for this news (the story's real home)
                break
        for img in soup.find_all("img", src=True):
            src, w = img["src"], img.get("width") or ""
            if src.startswith("http") and not _SKIP_IMG.search(src) and not (w.isdigit() and int(w) < 150):
                image = src
                break

    msg_id = (msg.get("Message-ID") or msg.get("Subject") or "").strip()
    try:
        published = parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
    except (TypeError, ValueError):
        published = None
    name, address = parseaddr(msg.get("From") or "")
    return FeedItem(
        url=link or f"{fallback_url}#email-{hashlib.sha1(msg_id.encode()).hexdigest()[:16]}",
        title=str(msg.get("Subject") or "Newsletter").strip()[:500],
        summary=text or None,
        author=name or address or None,
        published_at=published,
        image_url=image,
        extra={"email_from": address},
    )


def latest(url: str, senders_spec: str | None, limit: int) -> list[FeedItem]:
    if not enabled():
        raise NewsletterError("The newsletter inbox isn't set up (NEWSLETTER_IMAP_HOST, _USER and _PASSWORD).")
    senders = senders_from(senders_spec, url)
    items = []
    for msg in _recent_messages():
        if sender_matches(parseaddr(msg.get("From") or "")[1], senders):
            items.append(to_item(msg, senders, url.split("#", 1)[0]))
            if len(items) >= limit:
                break
    return items
