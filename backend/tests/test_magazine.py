"""Magazine setup: WordPress filters, cards, article clean-up, issue order, HTML and Word export, API errors."""

from __future__ import annotations

import io
import zipfile

import httpx
import pytest

from app.services import magazine as svc

CATEGORIES = [
    {"id": 129, "name": "Events &amp; Opportunities", "parent": 0, "count": 200},
    {"id": 156, "name": "Funding", "parent": 129, "count": 135},
    {"id": 229, "name": "Events", "parent": 129, "count": 1900},
    {"id": 175, "name": "Business", "parent": 0, "count": 50},
    {"id": 173, "name": "Editors Pick", "parent": 0, "count": 69},
    {"id": 182, "name": "Highlights", "parent": 0, "count": 3744},
]
TAGS = [{"id": 185, "name": "#Entrepreneurship", "count": 4}, {"id": 999, "name": "Unused", "count": 0}]


def _post(pid: int, cats: list[int], title: str = "Story", content: str = "<p>Body text.</p>") -> dict:
    return {
        "id": pid,
        "date": "2026-11-26T11:12:31",
        "date_gmt": "2026-11-26T16:12:31",
        "link": f"https://potomac24.com/story-{pid}/",
        "title": {"rendered": title},
        "excerpt": {"rendered": "<p>A short summary of the story [&hellip;]</p>"},
        "content": {"rendered": content},
        "categories": cats,
        "tags": [],
        "_embedded": {
            "wp:featuredmedia": [
                {
                    "alt_text": "Photo",
                    "source_url": f"https://potomac24.com/wp-content/uploads/p{pid}.jpg",
                    "media_details": {
                        "sizes": {
                            "medium_large": {"source_url": f"https://potomac24.com/wp-content/uploads/p{pid}-768x512.jpg"},
                            "large": {"source_url": f"https://potomac24.com/wp-content/uploads/p{pid}-1024x683.jpg"},
                        }
                    },
                }
            ]
        },
    }


POSTS = {
    1: _post(1, [182, 156], "Maryland Launches &#8220;Grant&#8221; Program"),
    2: _post(2, [229], "Pitch Night", "<div class='wp-block'><p>Hello <strong>world</strong> "
             "<a href='/about/'>about</a></p><script>alert(1)</script>"
             "<figure><img src='data:x' data-src='https://potomac24.com/wp-content/uploads/p2-300x200.jpg'></figure>"
             "<p><img src='https://potomac24.com/wp-content/uploads/inline.png' style='x' onerror='y'></p>"
             "<p>&nbsp;</p><iframe src='https://youtube.com/x'></iframe><h1>Sub</h1></div>"),
    3: _post(3, [175], "Business Brief"),
}


@pytest.fixture
def wp(monkeypatch):
    """A fake WordPress API; records every request."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path.removeprefix("/wp-json/wp/v2")
        p = request.url.params
        if path == "/categories":
            return httpx.Response(200, json=CATEGORIES, headers={"x-wp-totalpages": "1"})
        if path == "/tags":
            return httpx.Response(200, json=TAGS, headers={"x-wp-totalpages": "1"})
        if path == "/posts":
            if p.get("include"):
                ids = [int(i) for i in p["include"].split(",")]
                return httpx.Response(200, json=[POSTS[i] for i in ids if i in POSTS])
            if int(p.get("page", 1)) > 1:
                return httpx.Response(400, json={"code": "rest_post_invalid_page_number"})
            items = [POSTS[1], POSTS[2]]
            return httpx.Response(200, json=items, headers={"x-wp-total": "2", "x-wp-totalpages": "1"})
        return httpx.Response(404, json={})

    monkeypatch.setattr(svc, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    svc.clear_cache()
    yield seen
    svc.clear_cache()


def test_taxonomy_hides_layout_slots_and_unused_tags(wp):
    tax = svc.taxonomy()
    ids = {c["id"] for c in tax["categories"]}
    assert 182 not in ids and {129, 156, 173} <= ids
    assert next(c for c in tax["categories"] if c["id"] == 129)["name"] == "Events & Opportunities"
    assert next(c for c in tax["categories"] if c["id"] == 173)["special"] is True
    assert [t["id"] for t in tax["tags"]] == [185]


def test_search_sends_filters_and_expands_sub_sections(wp):
    from datetime import date

    page = svc.search_posts(after=date(2026, 11, 1), before=date(2026, 11, 30), categories=[129], tags=[185], q=" grant ")
    params = [r for r in wp if r.url.path.endswith("/posts")][-1].url.params
    assert params["after"] == "2026-11-01T00:00:00" and params["before"] == "2026-11-30T23:59:59"
    assert set(params["categories"].split(",")) == {"129", "156", "229"}
    assert params["tags"] == "185" and params["search"] == "grant" and params["orderby"] == "date"
    assert page["total"] == 2
    first = page["items"][0]
    assert first["title"] == "Maryland Launches “Grant” Program"
    assert first["section"] == "Funding"  # the "Highlights" layout slot is skipped
    assert first["image"].endswith("p1-768x512.jpg")
    assert first["excerpt"] == "A short summary of the story"
    assert first["date"].startswith("2026-11-26T16:12:31")


def test_page_past_the_end_is_empty(wp):
    assert svc.search_posts(page=3)["items"] == []


def test_firewall_block_is_explained(monkeypatch):
    blocked = httpx.MockTransport(lambda r: httpx.Response(403, text="<html>blocked</html>"))
    monkeypatch.setattr(svc, "_http_client", lambda: httpx.Client(transport=blocked))
    svc.clear_cache()
    with pytest.raises(svc.WPError, match="HTTP 403"):
        svc.taxonomy()


def test_clean_body_strips_theme_markup_and_keeps_content():
    out = svc.clean_body(POSTS[2]["content"]["rendered"], "https://potomac24.com/story-2/", skip_image="https://potomac24.com/wp-content/uploads/p2-1024x683.jpg")
    assert "<script" not in out and "<iframe" not in out and "wp-block" not in out and "onerror" not in out
    assert '<a href="https://potomac24.com/about/" rel="noopener" target="_blank">about</a>' in out
    assert "p2-300x200.jpg" not in out  # the hero photo in another size is not repeated
    assert '<img alt="" src="https://potomac24.com/wp-content/uploads/inline.png"/>' in out
    assert "<h2>Sub</h2>" in out
    assert "&nbsp;" not in out and "<p>\xa0</p>" not in out


def test_issue_keeps_order_groups_sections_and_reports_missing(wp):
    opts = svc.MagazineOptions(post_ids=[2, 3, 1, 42, 2], title="November", group_by_section=True)
    issue = svc.build_issue(opts)
    assert [a.id for a in issue.articles] == [2, 3, 1]
    assert issue.missing == [42]
    assert [s for s, _ in issue.sections()] == ["Events", "Business", "Funding"]
    assert issue.cover_image.endswith("p2-1024x683.jpg")
    picked_cover = svc.build_issue(opts.model_copy(update={"cover_post_id": 3}))
    assert picked_cover.cover_image.endswith("p3-1024x683.jpg")


def test_html_has_cover_contents_and_stories(wp):
    issue = svc.build_issue(svc.MagazineOptions(post_ids=[1, 2], title="Nov <Issue>", intro="Hi", layout="columns"))
    html = svc.render_html(issue)
    assert html.startswith("<!DOCTYPE html>")
    assert "<h1>Nov &lt;Issue&gt;</h1>" in html
    assert 'href="#a-1"' in html and 'id="a-1"' in html and 'id="a-2"' in html
    assert 'class="layout-columns"' in html
    assert "Read online:" in html


def test_excerpt_mode_uses_summary(wp):
    issue = svc.build_issue(svc.MagazineOptions(post_ids=[2], full_text=False))
    assert issue.articles[0].body_html == "<p>A short summary of the story</p>"


def test_docx_export(wp, monkeypatch):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (40, 90, 140)).save(buf, "PNG")
    monkeypatch.setattr(svc, "_fetch_image", lambda url: svc.normalize_image(buf.getvalue()))
    from app.services.magazine_docx import render_docx

    data = render_docx(svc.build_issue(svc.MagazineOptions(post_ids=[1, 2], title="November")))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode()
        media = [n for n in z.namelist() if n.startswith("word/media/")]
    assert "November" in xml and "Pitch Night" in xml and "Read online" in xml
    assert media  # photos embedded


def test_normalize_image_downscales():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (3000, 1500)).save(buf, "PNG")
    data, mime = svc.normalize_image(buf.getvalue())
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).width == svc.IMAGE_MAX_WIDTH
    assert svc.normalize_image(b"not an image") is None


def test_api_endpoints(api, wp, monkeypatch):
    assert api.get("/api/magazine/taxonomy").status_code == 200
    r = api.get("/api/magazine/posts", params={"after": "2026-11-01", "before": "2026-11-30", "categories": "156"})
    assert r.status_code == 200 and len(r.json()["items"]) == 2
    assert api.get("/api/magazine/posts", params={"after": "2026-12-01", "before": "2026-11-01"}).status_code == 422
    assert api.get("/api/magazine/posts", params={"categories": "1,x"}).status_code == 422

    r = api.post("/api/magazine/export", json={"post_ids": [1, 42]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["x-missing-posts"] == "42"
    assert api.post("/api/magazine/export", json={"post_ids": [42]}).status_code == 404
    assert api.post("/api/magazine/export", json={"post_ids": []}).status_code == 422

    monkeypatch.setattr(svc, "_fetch_image", lambda url: None)
    r = api.post("/api/magazine/export?format=docx", json={"post_ids": [1], "title": "Nov Issue"})
    assert r.status_code == 200 and "wordprocessingml" in r.headers["content-type"]
    assert 'filename="nov-issue-' in r.headers["content-disposition"]

    def no_engine(_issue):
        raise svc.PdfEngineMissing("not installed")

    monkeypatch.setattr(svc, "render_pdf", no_engine)
    assert api.post("/api/magazine/export?format=pdf", json={"post_ids": [1]}).status_code == 503


def test_api_reports_site_errors(api, monkeypatch):
    monkeypatch.setattr(svc, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    svc.clear_cache()
    r = api.get("/api/magazine/posts")
    assert r.status_code == 502 and "Potomac24" in r.json()["detail"]
