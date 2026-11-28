from email.message import EmailMessage

import pytest

from app.services.fetch import newsletter


def _email(sender: str, subject: str, html: str, date: str = "Mon, 23 Nov 2026 14:00:00 -0500") -> EmailMessage:
    m = EmailMessage()
    m["From"] = sender
    m["Subject"] = subject
    m["Date"] = date
    m["Message-ID"] = f"<{abs(hash(subject))}@mail.test>"
    m.set_content("Plain-text version of " + subject)
    m.add_alternative(html, subtype="html")
    return m


NEWSLETTER = """<html><head><style>p{color:red}</style></head><body>
<img src="https://mail.tedcomd.com/open.gif" width="1">
<img src="https://cdn.tedcomd.com/images/expo-2026.jpg" width="600">
<a href="https://www.tedcomd.com/">Home</a>
<p>TEDCO invests $250,000 in three Baltimore startups.</p>
<a href="https://www.tedcomd.com/news/tedco-invests-in-three-startups">Read more</a>
<a href="https://www.tedcomd.com/unsubscribe?u=1">Unsubscribe</a>
</body></html>"""


@pytest.mark.parametrize("address,senders,ok", [
    ("news@tedcomd.com", ["tedcomd.com"], True),
    ("info@mail.tedcomd.com", ["tedcomd.com"], True),  # subdomains of a listed domain count
    ("news@nottedcomd.com", ["tedcomd.com"], False),
    ("press@umbc.edu", ["news@umbc.edu"], False),  # an exact address only matches itself
    ("news@umbc.edu", ["news@umbc.edu"], True),
])
def test_sender_matching(address, senders, ok):
    assert newsletter.sender_matches(address, senders) is ok


def test_senders_default_to_the_feed_domain():
    assert newsletter.senders_from(None, "https://www.tedcomd.com/#newsletter") == ["tedcomd.com"]
    assert newsletter.senders_from("tedcomd.com, News@TEDCO.md", "") == ["tedcomd.com", "news@tedco.md"]


def test_email_becomes_an_item_with_its_text_link_and_image():
    item = newsletter.to_item(_email("TEDCO <news@tedcomd.com>", "TEDCO backs three startups", NEWSLETTER),
                              ["tedcomd.com"], "https://tedcomd.com/")
    assert item.title == "TEDCO backs three startups"
    assert item.url == "https://www.tedcomd.com/news/tedco-invests-in-three-startups"  # not Home, not Unsubscribe
    assert item.image_url == "https://cdn.tedcomd.com/images/expo-2026.jpg"  # not the tracking pixel
    assert "Plain-text version" in item.summary  # the email's own text travels with the item
    assert item.author == "TEDCO"
    assert item.published_at.isoformat() == "2026-11-23T14:00:00-05:00"


def test_email_without_own_link_gets_a_stable_unique_url():
    m = _email("news@tedcomd.com", "Holiday hours", "<p>Closed Friday.</p>")
    a = newsletter.to_item(m, ["tedcomd.com"], "https://tedcomd.com/")
    b = newsletter.to_item(m, ["tedcomd.com"], "https://tedcomd.com/")
    assert a.url == b.url and a.url.startswith("https://tedcomd.com/#email-")


def test_latest_filters_by_sender(monkeypatch):
    msgs = [
        _email("news@tedcomd.com", "TEDCO one", NEWSLETTER),
        _email("deals@shop.test", "Black Friday", "<p>Sale</p>"),
        _email("TEDCO <info@mail.tedcomd.com>", "TEDCO two", "<p>Two</p>"),
    ]
    monkeypatch.setattr(newsletter, "enabled", lambda: True)
    monkeypatch.setattr(newsletter, "_recent_messages", lambda: msgs)
    items = newsletter.latest("https://www.tedcomd.com/#newsletter", None, 10)
    assert [i.title for i in items] == ["TEDCO one", "TEDCO two"]


def test_latest_explains_when_not_set_up(monkeypatch):
    monkeypatch.setattr(newsletter, "enabled", lambda: False)
    with pytest.raises(newsletter.NewsletterError, match="isn't set up"):
        newsletter.latest("https://x.test/", None, 5)


def test_org_with_newsletter_sender_gets_a_newsletter_feed(api, monkeypatch):
    r = api.patch("/api/sources/potomac24/orgs/tedco", json={"newsletter_from": "tedcomd.com"})
    assert r.status_code == 200 and r.json()["newsletter_from"] == "tedcomd.com"

    tedco = next(o for o in api.get("/api/sources/potomac24").json()["organizations"] if o["id"] == "tedco")
    assert not any(f["type"] == "newsletter" for f in tedco["feeds"])  # inbox not configured: no feed

    monkeypatch.setattr(newsletter, "enabled", lambda: True)
    data = api.get("/api/sources/potomac24").json()
    assert data["newsletter_enabled"] is True
    tedco = next(o for o in data["organizations"] if o["id"] == "tedco")
    [feed] = [f for f in tedco["feeds"] if f["type"] == "newsletter"]
    assert feed["url"] == "https://tedcomd.com/#newsletter" and feed["selectors"] == {"from": "tedcomd.com"}
