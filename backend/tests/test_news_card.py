"""The Potomac24 news card (no AI) and an organization's own logo and photo from its website."""

import io

import pytest
from PIL import Image

from app.services import news_card, org_images


def _png(w, h, color=(200, 30, 30, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def test_card_is_a_wide_jpeg_with_or_without_a_logo():
    for logo in (None, _png(300, 120), b"not a picture", _png(16, 16)):
        data = news_card.render("TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems", "Funding", "TEDCO", logo)
        img = Image.open(io.BytesIO(data))
        assert img.format == "JPEG" and img.size == (1200, 675)


def test_a_very_long_headline_still_fits():
    data = news_card.render("A very long headline about Maryland innovation " * 8, "News", "An Organization With A Very Long Name " * 3)
    assert Image.open(io.BytesIO(data)).size == (1200, 675)


def test_no_headline_no_card():
    with pytest.raises(news_card.CardError):
        news_card.render("  ", "News")


def test_card_candidate_is_stored_and_free_to_use(db):
    from app.models import Upload

    c = news_card.candidate(db, "Acme raises $5M", "Funding", "Acme")
    assert c["provider"] == "card" and c["safe"] and c["credit"] == "Potomac24"
    assert db.query(Upload).count() == 1
    news_card.drop_uploads(db, [c])
    db.flush()
    assert db.query(Upload).count() == 0


def test_website_logo_and_photo_are_found():
    html = """<html><head>
      <meta property="og:image" content="/img/share.jpg">
      <link rel="icon" href="/favicon.ico">
      <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
      <script type="application/ld+json">{"@type": "Organization", "logo": {"url": "https://acme.test/logo.svg"}}</script>
    </head><body><img class="site-logo" src="/img/logo.png"></body></html>"""
    found = org_images.parse(html, "https://acme.test/")
    assert found["photo"] == "https://acme.test/img/share.jpg"
    assert found["logo"] == "https://acme.test/img/logo.png"  # the SVG can't be drawn: the next one


def test_a_post_logo_wins_and_the_website_is_read_once_a_week(db, monkeypatch):
    reads = []
    monkeypatch.setattr(org_images, "_read_site", lambda url: reads.append(url) or {"logo": "https://acme.test/l.png", "photo": None})
    assert org_images.lookup(db, "acme", "https://acme.test/")["logo"] == "https://acme.test/l.png"
    org_images.remember_logo(db, "acme", "https://media.licdn.com/acme.png", "linkedin")
    assert org_images.lookup(db, "acme", "https://acme.test/")["logo"] == "https://media.licdn.com/acme.png"
    assert reads == ["https://acme.test/"]


def test_redraw_card_endpoint_uses_the_current_headline(api, db):
    from app.models import GeneratedArticle

    a = GeneratedArticle(headline="Old headline", slug="s", body_md="Text.", status="draft", image_candidates=[])
    db.add(a)
    db.commit()
    a.headline = "Edited headline by the editor"
    db.commit()
    r = api.post(f"/api/articles/{a.id}/images/card")
    assert r.status_code == 200, r.text
    body = r.json()
    cards = [c for c in body["image_candidates"] if c["provider"] == "card"]
    assert len(cards) == 1 and cards[0]["card"]["headline"] == "Edited headline by the editor"
    assert body["image_url"] == cards[0]["url"]
    again = api.post(f"/api/articles/{a.id}/images/card").json()
    assert len([c for c in again["image_candidates"] if c["provider"] == "card"]) == 1  # replaced, not piled up


def _draft_with_photo(db, safe=False):
    from app.models import GeneratedArticle, Upload

    up = Upload(id="a" * 32, filename="p.png", content_type="image/png", size=0, data=_png(800, 500, (10, 90, 200, 255)))
    db.add(up)
    photo = {"url": "/api/uploads/" + "a" * 32, "credit": "Photo: TEDCO", "provider": "source", "safe": safe, "outlet": "TEDCO"}
    a = GeneratedArticle(headline="Acme raises $5M", slug="d", body_md="Text.", status="draft", image_candidates=[photo])
    db.add(a)
    db.commit()
    return a, photo


def test_card_studio_gets_only_the_drafts_own_pictures(api, db):
    a, photo = _draft_with_photo(db)
    r = api.get(f"/api/articles/{a.id}/images/photo", params={"url": photo["url"]})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"  # see-through kept
    r = api.get(f"/api/articles/{a.id}/images/photo", params={"url": "http://169.254.169.254/latest/meta-data"})
    assert r.status_code == 404  # not an open proxy


def test_designed_card_keeps_the_photos_credit_and_rights(api, db):
    from app.models import Upload

    a, photo = _draft_with_photo(db, safe=False)
    db.add(Upload(id="b" * 32, filename="card.jpg", content_type="image/jpeg", size=3, data=b"\xff\xd8\xff"))
    db.add(Upload(id="c" * 32, filename="card2.jpg", content_type="image/jpeg", size=3, data=b"\xff\xd8\xff"))
    db.commit()
    body = api.post(f"/api/articles/{a.id}/images/design", json={"upload_id": "b" * 32, "template": "overlay", "photo_url": photo["url"]}).json()
    card = body["image_candidates"][0]
    assert card["provider"] == "design" and card["design_template"] == "overlay"
    assert card["credit"] == "Photo: TEDCO" and card["safe"] is False and card["based_on"] == photo["url"]
    assert body["image_url"] == card["url"]
    plain = api.post(f"/api/articles/{a.id}/images/design", json={"upload_id": "c" * 32, "template": "classic"}).json()["image_candidates"][0]
    assert plain["credit"] == "Potomac24" and plain["safe"] is True
    r = api.post(f"/api/articles/{a.id}/images/design", json={"upload_id": "c" * 32, "template": "x", "photo_url": "https://elsewhere.test/p.jpg"})
    assert r.status_code == 404
