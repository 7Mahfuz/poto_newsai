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


def _article(body: str, link: str = "https://potomac24.com/story-1/") -> svc.Article:
    return svc.Article(id=1, title="T", section="News", date=None, link=link, image=None, image_alt="", excerpt="", body_html=body)


def test_qr_code_is_set_into_each_story_text_bottom_right_by_default(wp):
    html = svc.render_html(svc.build_issue(svc.MagazineOptions(post_ids=[1, 2])))
    assert html.count('<div class="qr">') == 2
    body = html.split('id="a-1"')[1].split("</article>")[0].split('<div class="body">')[1].split('<p class="readmore">')[0]
    assert '<div class="qr">' in body  # inside the story text, not a row of its own after it
    assert ".qr { float: right;" in html


def test_qr_top_right_goes_before_the_first_paragraph_and_bottom_right_before_the_last():
    o = svc.MagazineOptions(post_ids=[1])
    body = "<p>First.</p><p>Middle.</p><p>Last.</p>"
    top = svc.body_with_qr(_article(body), o.model_copy(update={"qr_position": "top-right"}))
    assert top.startswith('<div class="qr">') and top.endswith(body)
    bottom = svc.body_with_qr(_article(body), o)
    assert bottom.index("Middle.") < bottom.index('<div class="qr">') < bottom.index("<p>Last.</p>")
    assert bottom.count('<div class="qr">') == 1
    only_list = svc.body_with_qr(_article("<ul><li>a</li></ul>"), o)
    assert only_list.endswith("</div>") and '<div class="qr">' in only_list


def test_qr_off_or_no_web_link_leaves_the_text_alone():
    body = "<p>One.</p><p>Two.</p>"
    assert svc.body_with_qr(_article(body), svc.MagazineOptions(post_ids=[1], qr_code=False)) == body
    assert svc.body_with_qr(_article(body, link=""), svc.MagazineOptions(post_ids=[1])) == body
    with pytest.raises(ValueError):
        svc.MagazineOptions(post_ids=[1], qr_position="bottom-left")


def test_qr_png_encodes_the_story_link():
    png = svc.qr_png("https://potomac24.com/story-1/")
    assert png and png.startswith(b"\x89PNG")
    assert svc.qr_png("javascript:alert(1)") is None


def test_docx_has_qr_picture_per_story(wp, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_image", lambda url: None)  # no photos: any picture is a QR code
    from app.services.magazine_docx import render_docx

    def media(**kw):
        data = render_docx(svc.build_issue(svc.MagazineOptions(post_ids=[1, 2], **kw)))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return [n for n in z.namelist() if n.startswith("word/media/") and n.endswith(".png")]

    with_qr = len(media())
    assert with_qr - len(media(qr_code=False)) == 2


def test_docx_qr_floats_inside_the_text_on_the_right(wp, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_image", lambda url: None)
    from docx import Document

    from app.services.magazine_docx import render_docx

    for position in ("top-right", "bottom-right"):
        data = render_docx(svc.build_issue(svc.MagazineOptions(post_ids=[1, 2], qr_position=position)))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode()
        assert xml.count("<wp:anchor") == 2 and xml.count("<wp:inline") == 1  # a floating QR per story; the cover logo is the only inline picture
        assert xml.count("<wp:wrapSquare") == 2 and "<wp:align>right</wp:align>" in xml
        # the picture sits in a paragraph that has text (the text wraps around it), not in a row of its own
        doc = Document(io.BytesIO(data))
        holders = [p for p in doc.paragraphs if "<wp:anchor" in p._p.xml]
        assert len(holders) == 2 and all(p.text.strip() for p in holders)


def test_design_defaults_keep_the_classic_look(wp):
    html = svc.render_html(svc.build_issue(svc.MagazineOptions(post_ids=[1])))
    assert "--accent: #b24a26" in html and "font-size: 11.0pt" in html
    assert "Georgia" in html.split("body { font-family:")[-1].split(";")[0]


def test_leaf_theme_font_and_size_apply_to_html(wp):
    o = svc.MagazineOptions(post_ids=[1], design_theme="leaf", font_family="verdana", text_size="large")
    html = svc.render_html(svc.build_issue(o))
    assert "--accent: #3b7a4a" in html and "--paper: #f4f8ec" in html
    assert "body { font-family: Verdana," in html and "font-size: 12.65pt" in html
    assert "background: #f4f8ec;" in html.split("@page {")[-1].split("@bottom-left")[0]  # PDF pages are tinted
    small = svc.render_html(svc.build_issue(svc.MagazineOptions(post_ids=[1], text_size="small")))
    assert "font-size: 10.12pt" in small


def test_design_options_reject_unknown_values():
    with pytest.raises(ValueError):
        svc.MagazineOptions(post_ids=[1], font_family="comic-sans")
    with pytest.raises(ValueError):
        svc.MagazineOptions(post_ids=[1], design_theme="neon")


def test_docx_uses_chosen_font_size_and_theme(wp, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_image", lambda url: None)
    from app.services.magazine_docx import render_docx

    o = svc.MagazineOptions(post_ids=[1], design_theme="leaf", font_family="arial", text_size="large")
    with zipfile.ZipFile(io.BytesIO(render_docx(svc.build_issue(o)))) as z:
        styles = z.read("word/styles.xml").decode()
        body = z.read("word/document.xml").decode()
    assert 'w:ascii="Arial"' in styles and 'w:val="25"' in styles  # body 11pt x 1.15 = 12.5pt (25 half-points)
    assert "3B7A4A" in body and "B24A26" not in body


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


# --- Covers -------------------------------------------------------------------------------------------------------

from app.services import magazine_covers as covers  # noqa: E402


def test_default_cover_is_classic_with_logo_title_and_cover_lines(wp):
    issue = svc.build_issue(svc.MagazineOptions(post_ids=[1, 2, 3], title="Nov Issue", subtitle="Founders"))
    html = svc.render_html(issue)
    assert 'class="cover cover-classic"' in html and "data:image/png;base64," in html  # logo inline
    assert "Nov Issue" in html and "Founders" in html and "Pitch Night" in html and "{{" not in html
    assert "p1-1024x683.jpg" in html  # first story's photo


def test_every_design_renders_and_accent_colour_applies(wp):
    opts = svc.MagazineOptions(post_ids=[1, 2], cover_color="#123abc", cover_kicker="Special edition", cover_lines=False)
    issue = svc.build_issue(opts)
    for d in covers.DESIGNS:
        page = svc.render_cover_page(issue, style=d)
        assert f"cover-{d}" in page and "Special edition" in page and "{{" not in page
        assert "--cover-accent: #123abc" in page and "cover-lines" not in page.split("</style>")[-1]


def test_custom_cover_is_sanitized_and_filled(wp):
    evil = (
        "<html><head><style>@import url(x.css); .cv-mine{color:red}</style><script>alert(1)</script></head>"
        "<body><div class='cv cv-mine' onclick='x()'><h1>{{title}}</h1><a href='javascript:alert(1)'>x</a>"
        "<img src='https://example.com/a.jpg'><iframe src='https://evil'></iframe></div></body></html>"
    )
    clean = covers.sanitize(evil)
    assert "script" not in clean and "onclick" not in clean and "javascript" not in clean
    assert "iframe" not in clean and "@import" not in clean and ".cv-mine{color:red}" in clean
    issue = svc.build_issue(svc.MagazineOptions(post_ids=[1], title="<Mine>", cover_style="custom", cover_html=evil))
    html = svc.render_html(issue)
    assert "cover-custom" in html and "&lt;Mine&gt;" in html and "alert(1)" not in html
    assert "https://example.com/a.jpg" in svc.image_urls(issue)
    with pytest.raises(covers.CoverHtmlError):
        covers.sanitize("<script>only</script>")


def test_broken_custom_cover_falls_back_to_classic(wp):
    issue = svc.build_issue(svc.MagazineOptions(post_ids=[1], cover_style="custom", cover_html="<script>x</script>"))
    assert "cover-classic" in svc.render_html(issue)


def _png() -> str:
    import base64

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 85), (10, 40, 90)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_uploaded_cover_page_and_photo(api, wp, monkeypatch):
    up = api.post("/api/uploads", json={"filename": "cover.png", "data_base64": _png()}).json()
    body = {"post_ids": [1, 2], "cover_style": "upload", "cover_upload_id": up["id"]}
    html = api.post("/api/magazine/export", json=body).text
    assert "cover-upload" in html and f"/api/uploads/{up['id']}" in html

    photo = {"post_ids": [1], "cover_style": "bold", "cover_upload_id": up["id"], "cover_upload_role": "photo"}
    html = api.post("/api/magazine/export", json=photo).text
    assert "cover-bold" in html and f"/api/uploads/{up['id']}" in html and "p1-1024x683.jpg" not in html.split("</section>")[0]

    # Word: the upload comes from the database, never over HTTP.
    fetched: list[str] = []
    monkeypatch.setattr(svc, "_fetch_image", lambda url: fetched.append(url))
    r = api.post("/api/magazine/export?format=docx", json=body)
    assert r.status_code == 200 and not any("/api/uploads/" in u for u in fetched)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert any(n.startswith("word/media/") for n in z.namelist())

    missing = {**body, "cover_upload_id": "0" * 32}
    assert api.post("/api/magazine/export", json=missing).status_code == 422
    assert api.post("/api/magazine/export", json={"post_ids": [1], "cover_style": "upload"}).status_code == 422


def test_cover_gallery_and_clean_endpoints(api, wp):
    r = api.post("/api/magazine/covers", json={"post_ids": [1, 2], "cover_html": "<div class='cv'>{{title}}</div>"})
    data = r.json()
    assert r.status_code == 200 and [d["id"] for d in data["designs"]] == list(covers.DESIGNS)
    assert all("{{title}}" in d["source"] and "{{" not in d["html"] for d in data["designs"])
    assert data["custom"] and data["upload"] is None and "photo" in data["placeholders"]

    r = api.post("/api/magazine/cover/clean", json={"html": "<div onload='x'>{{title}}</div><script>1</script>"})
    assert r.json()["html"] == "<div>{{title}}</div>"
    assert api.post("/api/magazine/cover/clean", json={"html": "<script>1</script>"}).status_code == 422


def test_cover_ai(api, wp, monkeypatch):
    from app.services.llm import router as llm

    seen = {}

    class Fake:
        def complete_json(self, task, system, user):
            seen.update(task=task, system=system, user=user)
            return {
                "html": "<style>.cv-mine{background:#0d2f5f}</style><div class='cv cv-mine' onclick='x'>{{title}}</div>",
                "summary": "Navy background.",
                "fields": {"subtitle": "New sub", "color": "#AA0000", "bogus": "x", "title": ""},
            }, "fake:model"

    monkeypatch.setattr(llm, "get_router", lambda: Fake())
    r = api.post("/api/magazine/cover/ai", json={"options": {"post_ids": [1]}, "instruction": "make it navy"})
    out = r.json()
    assert r.status_code == 200 and seen["task"] == "cover_design" and "make it navy" in seen["user"]
    assert "{{title}}" in seen["user"] and "{{headlines}}" in seen["system"]  # starts from the current template
    assert "onclick" not in out["html"] and out["fields"] == {"subtitle": "New sub", "color": "#aa0000"}

    class Down:
        def complete_json(self, *a):
            raise llm.LLMError("all failed")

    monkeypatch.setattr(llm, "get_router", lambda: Down())
    r = api.post("/api/magazine/cover/ai", json={"options": {"post_ids": [1]}, "instruction": "make it navy"})
    assert r.status_code == 503 and "AI" in r.json()["detail"]


def test_cover_photo_made_by_ai(api, wp, monkeypatch):
    from app.services import image_edit

    asked = []
    monkeypatch.setattr(image_edit, "available", lambda: True)
    monkeypatch.setattr(image_edit, "generate", lambda d, shape="wide", text=None: asked.append((d, shape)) or (b"\xff\xd8\xffpicture", "image/jpeg"))
    # Empty description: the AI pictures the issue from its title and lead stories, in portrait for a cover.
    r = api.post("/api/magazine/cover/photo-ai", json={"options": {"post_ids": [1], "title": "Funding Special"}, "description": ""})
    assert r.status_code == 200, r.text
    out = r.json()
    assert "Funding Special" in out["description"] and asked[-1][1] == "portrait"
    assert api.get(f"/api/uploads/{out['id']}").status_code == 200
    # It works as the cover photo inside a design, like an uploaded one.
    html = api.post("/api/magazine/export?format=html", json={"post_ids": [1], "cover_upload_id": out["id"], "cover_upload_role": "photo"})
    assert html.status_code == 200 and out["id"] in html.text

    api.post("/api/magazine/cover/photo-ai", json={"options": {"post_ids": [1]}, "description": "Baltimore harbour at sunrise"})
    assert asked[-1][0] == "Baltimore harbour at sunrise"

    monkeypatch.setattr(image_edit, "available", lambda: False)
    r = api.post("/api/magazine/cover/photo-ai", json={"options": {"post_ids": [1]}, "description": "x"})
    assert r.status_code == 503 and "upload a photo" in r.json()["detail"]
