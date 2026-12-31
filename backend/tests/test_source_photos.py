"""A source with several photos: they go under the main picture, once, and slow work never undoes a move."""

import io

from PIL import Image

from app.models import GeneratedArticle, RawArticle
from app.services import body_images, images, source_photos, wordpress_send
from app.services.extract import extract_html
from tests.test_api_compose import fake_llm, two_stories  # noqa: F401  (fixtures)
from tests.test_api_review import draft  # noqa: F401  (fixture)

UP = "https://outlet.test/wp-content/uploads/"
WORDS = "The columnist walked through the city and took a photo of what he saw there that day. " * 5
PAGE = f"""<html><head><title>Year in photos</title><meta property="og:image" content="{UP}main-1200x800.jpg"></head><body>
<header><img src="/logo.png"></header><article><h1>Year in photos</h1><p>{WORDS}</p>
<figure><img src="{UP}main-780x520.jpg"></figure><p>{WORDS}</p>
<figure><img src="{UP}bar-scaled.jpg?resize=780%2C427" alt="Fans [at] a bar"></figure><p>{WORDS}</p>
<figure><img src="{UP}icon-tiny-80x80.jpg"></figure><figure><img src="{UP}shutterstock_1.jpg"></figure>
<figure><img src="{UP}spacer.gif"></figure><figure><img src="{UP}bar.jpg"></figure><p>{WORDS}</p>
<figure><img src="{UP}sunset.jpg"></figure><p>{WORDS}</p></article></body></html>"""


def test_photos_in_the_article_only_and_each_once():
    doc = extract_html(PAGE, "https://outlet.test/1")
    assert [source_photos.key(p["url"]).rsplit("/", 1)[1] for p in doc.images] == ["main.jpg", "bar.jpg", "sunset.jpg"]
    assert doc.images[1]["alt"] == "Fans [at] a bar"
    assert source_photos.key("https://i0.wp.com/www.a.test/x-scaled.jpg?fit=9") == source_photos.key("https://a.test/x-300x200.jpg")
    assert source_photos.key("https://a.test/img?id=1") != source_photos.key("https://a.test/img?id=2")


def _raw(*urls, main=None):
    return RawArticle(url="https://outlet.test/1", title="t", image_url=main, images=[{"url": u, "alt": ""} for u in urls])


def test_under_the_main_picture():
    several = _raw(UP + "main-780x520.jpg", UP + "a (1).jpg", UP + "b.jpg", main=UP + "main.jpg")
    cands = source_photos.candidates([_raw(main=UP + "other.jpg"), several])
    assert [c["url"] for c in cands] == [UP + "other.jpg", UP + "main.jpg", UP + "a (1).jpg", UP + "b.jpg"]
    body, n = source_photos.under_main("Text.", UP + "main.jpg", cands, [several])
    assert n == 2 and body_images.split(body)[0] == ["Text."] and body.endswith("\n\nText.")
    assert all(body_images.has(body_images.urls(body), c["url"]) for c in cands[2:])
    assert source_photos.under_main(body, UP + "main.jpg", cands, [several]) == (body, 0)  # not twice
    one = _raw(UP + "main-780x520.jpg", main=UP + "main.jpg")
    assert source_photos.under_main("Text.", UP + "main.jpg", source_photos.candidates([one]), [one]) == ("Text.", 0)


def test_button_for_an_older_draft(api, db, draft, monkeypatch):  # noqa: F811
    import app.services.extract as extract

    monkeypatch.setattr(extract, "fetch_and_extract", lambda url, http, apify=False: extract_html(PAGE, url))
    draft.image_url = UP + "main.jpg"
    draft.image_candidates = [images.source_candidate(UP + "main.jpg", "Outlet", "https://outlet.test/1")]
    db.commit()
    d = api.post(f"/api/articles/{draft.id}/images/source").json()
    assert d["body_md"].count("![") == 2 and len(d["image_candidates"]) == 3 and not d["fact_check"].get("stale")
    assert len(d["sources"][0]["images"]) == 3
    urls = [c["url"] for c in d["image_candidates"]]
    d = api.patch(f"/api/articles/{draft.id}", json={"image_rights_confirmed": True, "image_rights_urls": urls}).json()
    assert all(c["rights_confirmed"] for c in d["image_candidates"])
    draft.status = "published"
    db.commit()
    assert api.post(f"/api/articles/{draft.id}/images/source").status_code == 409


def test_slow_work_keeps_a_picture_placed_meanwhile(api, draft, sqlite_session_factory, monkeypatch):  # noqa: F811
    pic = "![](https://img.test/a.jpg)"

    def slow(*_a, **_k):
        with sqlite_session_factory() as other:
            a = other.get(GeneratedArticle, draft.id)
            a.body_md = f"{pic}\n\n{a.body_md}"
            a.image_candidates = [{"url": "https://img.test/a.jpg", "provider": "link"}]
            other.commit()
        return [{"url": "https://img.test/found.jpg", "provider": "pexels"}]

    monkeypatch.setattr(images, "find_candidates", slow)
    d = api.post(f"/api/articles/{draft.id}/images/search", json={"query": "bus stop"}).json()
    assert d["body_md"].startswith(pic) and len(d["image_candidates"]) == 2


def test_wordpress_gallery(db):
    buf = io.BytesIO()
    Image.new("RGB", (400, 300)).save(buf, "PNG")
    a = GeneratedArticle(id=1, headline="H", slug="h", body_md="![](/a.jpg)\n\n![](/b.jpg)\n\nText.\n\n![](/c.jpg)\n\nEnd.")
    out, left = wordpress_send.payload(a, lambda _url: buf.getvalue())
    c = out["content"]
    assert not left and c.count("wp:gallery") == 2
    assert c.index("[[p24-picture-0]]") < c.index("[[p24-picture-1]]") < c.index("<!-- /wp:gallery") < c.index("Text.") < c.index("[[p24-picture-2]]")


def test_a_new_draft_shows_them_and_a_rewrite_keeps_the_editors_choice(api, db, fake_llm, two_stories):  # noqa: F811
    a, b = two_stories["a"], two_stories["b"]
    a.image_url, a.images = UP + "main.jpg", [{"url": UP + f"{n}.jpg", "alt": ""} for n in ("one", "two")]
    b.image_url = UP + "b.jpg"
    db.commit()
    d = api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).json()
    assert d["image_url"] == UP + "main.jpg"
    assert body_images.split(d["body_md"])[1] == [(0, f'![]({UP}one.jpg "Photo: Outlet A")'), (0, f'![]({UP}two.jpg "Photo: Outlet A")')]
    kept = d["body_md"].split("\n\n", 1)[1]  # the editor takes the first one out
    api.patch(f"/api/articles/{d['id']}", json={"body_md": kept})
    again = api.post(f"/api/articles/{d['id']}/regenerate", json={}).json()
    assert "one.jpg" not in again["body_md"] and "two.jpg" in again["body_md"]
