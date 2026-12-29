"""Emails to the people who use NewsAI (invites, password links), sent through Resend (https://resend.com)."""

import logging
from html import escape

import httpx

from app.config import get_settings

log = logging.getLogger("newsai.mail")


class MailError(Exception):
    """Readable reason an email wasn't sent."""


def configured() -> bool:
    s = get_settings()
    return bool(s.resend_api_key.strip() and s.email_from.strip())


def app_url() -> str:
    """The web app's address for links in emails. Never taken from a request: that could be forged."""
    s = get_settings()
    return (s.app_url.strip() or s.cors_origins.split(",")[0].strip()).rstrip("/")


def send(to: str, subject: str, text: str, html: str) -> None:
    if not configured():
        raise MailError("Email isn't set up on the server (RESEND_API_KEY and EMAIL_FROM).")
    s = get_settings()
    try:
        r = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {s.resend_api_key.strip()}"},
            json={"from": s.email_from.strip(), "to": [to], "subject": subject, "text": text, "html": html},
            timeout=20,
        )
    except httpx.HTTPError as e:
        raise MailError("Resend couldn't be reached. Try again in a moment.") from e
    if r.is_success:
        return
    try:
        reason = str(r.json().get("message") or "")
    except (ValueError, AttributeError):
        reason = ""
    log.warning("Resend refused an email (%s): %s", r.status_code, reason[:300])
    if r.status_code == 429:
        raise MailError("Resend's sending limit is reached. Try again later.")
    if r.status_code == 401:
        raise MailError("Resend refused the API key. Check RESEND_API_KEY on the server.")
    raise MailError(f"Resend refused the email: {reason[:200] or r.status_code}")


def send_link(to: str, name: str, link: str, invite: bool) -> None:
    """The invite (choose your first password) or the reset link."""
    if invite:
        subject, button = "You're invited to NewsAI", "Choose your password"
        lead = "You have an account on NewsAI, the Potomac24 editor's desk. Choose a password to sign in."
        end = f"The link works once, for 7 days. Your sign-in email is {to}."
    else:
        subject, button = "Set a new NewsAI password", "Set a new password"
        lead = "Use this link to set a new password for your NewsAI account."
        end = "The link works once, for 1 hour. If you didn't ask for this, ignore this email: your password stays the same."
    text = f"Hello {name},\n\n{lead}\n\n{link}\n\n{end}\n"
    html = (
        '<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#222;max-width:480px">'
        f"<p>Hello {escape(name)},</p><p>{escape(lead)}</p>"
        f'<p><a href="{escape(link)}" style="display:inline-block;background:#b85c38;color:#fff;padding:11px 18px;'
        f'border-radius:8px;text-decoration:none">{button}</a></p>'
        f'<p style="font-size:13px;color:#666">{escape(end)}</p>'
        f'<p style="font-size:12px;color:#666;word-break:break-all">Button not working? Open {escape(link)}</p></div>'
    )
    send(to, subject, text, html)
