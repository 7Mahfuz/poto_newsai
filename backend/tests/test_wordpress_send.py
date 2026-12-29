"""Send to WordPress: approved stories only, once, as blocks, with readable errors."""

import base64
import io

import httpx
import pytest
from PIL import Image

from app.config import get_settings
from app.models import GeneratedArticle, Upload
from app.services import wordpress_send as wp

EDIT = "https://site.test/wp-admin/post.php?post=77&action=edit"


def _png(size=(2400, 1200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, (200, 30, 30, 128)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def story(db):
    db.add(Upload(id="a" * 32, filename="x.png", content_type="image/png", size=1, data=_png()))
    a = GeneratedArticle(
        headline="Council backs plan", slug="s", dek="Three new lines", status="approved",
        body_md='First *part*.\n\n![A bus](/api/uploads/' + "a" * 32 + ' "Photo: City")\n\n## Next\n\nEnd.',
        image_url="/api/uploads/" + "a" * 32, image_credit="City", p24_categories=["Maryland News"], tags=["transit"],
        originality_detail={"flagged": False}, fact_check={"verdict": "pass"},
    )
    db.add(a)
    db.commit()
    return a


@pytest.fixture
def site(monkeypatch):
    """A fake website: records what was sent and answers with .reply."""
    class Site:
        sent: list = []
        reply = httpx.Response(201, json={"post_id": 77, "created": True, "edit_url": EDIT, "warnings": []})

    s = Site()
    s.sent = []

    def post(url, json, headers, timeout):
        s.sent.append((url, json, headers))
        if isinstance(s.reply, Exception):
            raise s.reply
        return s.reply

    monkeypatch.setattr(wp.httpx, "post", post)
    monkeypatch.setattr(get_settings(), "wordpress_ai_url", "https://site.test/wp-json/potomac24-ai/v1")
    monkeypatch.setattr(get_settings(), "wordpress_ai_key", "test-key")
    return s


def test_blocks():
    out = wp.to_blocks("# Big\n\nA **b** [c](https://x.test/?a=1&b=2) <script>x</script>\n\n- one\n- two\n  1. deep\n\n"
                       "> **Get involved**\n> - **Apply:** [go](https://y.test)\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    assert '<!-- wp:heading -->\n<h2 class="wp-block-heading">Big</h2>' in out
    assert '<p>A <strong>b</strong> <a href="https://x.test/?a=1&amp;b=2">c</a> &lt;script&gt;x&lt;/script&gt;</p>' in out
    assert '<!-- wp:list-item -->\n<li>two<!-- wp:list {"ordered":true} -->' in out
    assert '<blockquote class="wp-block-quote"><!-- wp:paragraph -->\n<p><strong>Get involved</strong></p>' in out
    assert '<li><strong>Apply:</strong> <a href="https://y.test">go</a></li>' in out
    assert '<figure class="wp-block-table"><table>' in out
    for name in ("paragraph", "heading", "list", "list-item", "quote", "table"):
        assert out.count(f"<!-- wp:{name} ") + out.count(f"<!-- /wp:{name} ") == 2 * out.count(f"<!-- /wp:{name} ")


def test_send(api, db, story, site):
    r = api.post(f"/api/articles/{story.id}/wordpress", json={})
    assert r.status_code == 200, r.text
    assert r.json()["created"] and r.json()["warnings"] == []
    assert r.json()["article"]["wordpress"]["edit_url"] == EDIT
    assert r.json()["article"]["status"] == "approved"  # publishing is done in WordPress
    [(url, body, headers)] = site.sent
    assert url.endswith("/v1/drafts") and headers["X-NewsAI-Key"] == "test-key"
    assert body["newsai_id"] == story.id and body["categories"] == ["Maryland News"] and body["excerpt"] == "Three new lines"
    main, inside = body["pictures"]
    assert main["main"] and main["caption"] == "City" and not inside["main"] and inside["caption"] == "Photo: City"
    img = Image.open(io.BytesIO(base64.b64decode(main["data"])))
    assert img.format == "JPEG" and img.size == (1600, 800)
    c = body["content"]
    assert c.index("First") < c.index("[[p24-picture-1]]") < c.index("Next") < c.index("End.")


def test_only_approved(api, db, story, site):
    for status in ("draft", "rejected", "published"):
        story.status = status
        db.commit()
        assert api.post(f"/api/articles/{story.id}/wordpress", json={}).status_code == 409
    assert site.sent == []


def test_open_warnings_need_a_yes(api, db, story, site):
    story.fact_check = {"verdict": "fail"}
    db.commit()
    assert "fact_check_failed" in api.post(f"/api/articles/{story.id}/wordpress", json={}).json()["detail"]
    assert site.sent == []
    d = api.post(f"/api/articles/{story.id}/wordpress", json={"override": True}).json()["article"]
    assert d["fact_check"]["overrides"][0]["action"] == "send"


def test_not_connected(api, story, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "wordpress_ai_key", "")
    r = api.post(f"/api/articles/{story.id}/wordpress", json={})
    assert r.status_code == 409 and "isn't connected" in r.json()["detail"] and site.sent == []
    assert api.get("/api/settings/config").json()["keys"]["wordpress"] is False


def test_key_never_goes_over_plain_http(api, story, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "wordpress_ai_url", "http://site.test/wp-json/potomac24-ai/v1")
    assert "https" in api.post(f"/api/articles/{story.id}/wordpress", json={}).json()["detail"] and site.sent == []


def test_already_there_keeps_the_first_date(api, story, site):
    first = api.post(f"/api/articles/{story.id}/wordpress", json={}).json()["article"]["wordpress"]
    site.reply = httpx.Response(200, json={"post_id": 77, "created": False, "edit_url": EDIT, "warnings": []})
    r = api.post(f"/api/articles/{story.id}/wordpress", json={}).json()
    assert r["created"] is False and r["article"]["wordpress"] == first


def test_a_picture_that_fails_is_reported(api, db, story, site):
    story.image_url = "/api/uploads/" + "b" * 32  # deleted
    db.commit()
    r = api.post(f"/api/articles/{story.id}/wordpress", json={})
    assert r.status_code == 200 and "main picture" in r.json()["warnings"][0]
    assert "[[p24-picture-0]]" in site.sent[0][1]["content"]  # numbering follows the pictures that are sent


@pytest.mark.parametrize("reply, words", [
    (httpx.Response(401, json={"code": "p24_ai_wrong_key", "message": "x"}), "refused the key"),
    (httpx.Response(404, json={"code": "rest_no_route", "message": "x"}), "plugin"),
    (httpx.Response(403, text="<html>Wordfence</html>"), "firewall"),
    (httpx.Response(200, text="<html>hello</html>"), "didn't save"),
    (httpx.ReadTimeout("slow"), "never added twice"),
    (httpx.ConnectError("no"), "couldn't be reached"),
])
def test_refusals_are_readable(api, story, site, reply, words):
    site.reply = reply
    r = api.post(f"/api/articles/{story.id}/wordpress", json={})
    assert r.status_code == 502 and words in r.json()["detail"]
    assert api.get(f"/api/articles/{story.id}").json()["wordpress"] is None
