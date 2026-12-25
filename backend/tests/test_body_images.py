"""Pictures placed inside a story: kept through every edit, never part of the text the checks and the AI read."""

import io

from PIL import Image

from app.models import GeneratedArticle, Upload
from app.services import body_images, draft_info, editorial, news_card, pdf_export, writer
from tests.test_api_compose import fake_llm, two_stories  # noqa: F401  (fixtures)
from tests.test_api_review import draft  # noqa: F401  (fixture)

PIC = '![A lab](https://img.test/a.jpg "Lab in Baltimore. Photo: TEDCO (2026)")'
PIC2 = "![](/api/uploads/" + "b" * 32 + ")"
BODY = f"First.\n\n{PIC}\n\nSecond.\n\n## Next\n\nThird.\n\n{PIC2}"
TEXT = "First.\n\nSecond.\n\n## Next\n\nThird."


def test_text_and_pictures_come_apart_and_together():
    assert body_images.strip(BODY) == TEXT
    assert body_images.strip("No pictures\n\n\nhere") == "No pictures\n\n\nhere"
    assert body_images.put_back(TEXT, BODY) == BODY
    assert body_images.parse(PIC) == {"alt": "A lab", "url": "https://img.test/a.jpg", "caption": "Lab in Baltimore. Photo: TEDCO (2026)"}
    assert body_images.same_text(BODY, TEXT) and not body_images.same_text(BODY, TEXT + " More.")
    assert draft_info.word_count(BODY) == draft_info.word_count(TEXT) == 4
    # A longer rewrite: about the same depth, never between a subhead and its text; the last stays last
    got = body_images.put_back("a\n\n## b\n\nc\n\nd\n\ne\n\nf\n\ng\n\nh", BODY).split("\n\n")
    assert got[-1] == PIC2 and got.index(PIC) == 1
    assert body_images.put_back("only", BODY).count("![") == 2


def test_placing_a_picture_keeps_the_checks(api, draft):  # noqa: F811
    text = draft.body_md
    d = api.patch(f"/api/articles/{draft.id}", json={"body_md": f"{PIC}\n\n{text}"}).json()
    assert PIC in d["body_md"] and not d["fact_check"].get("stale") and d["word_count"] == draft_info.word_count(text)
    d = api.patch(f"/api/articles/{draft.id}", json={"body_md": f"{PIC}\n\n{text} Changed."}).json()
    assert d["fact_check"]["stale"]


def test_rights_of_a_placed_picture(api, db, draft):  # noqa: F811
    url = "https://img.test/a (1).jpg"
    draft.image_candidates = [{"url": url, "credit": "Photo: Outlet", "provider": "source", "safe": False}]
    draft.body_md = f"Text.\n\n![](https://img.test/a%20%281%29.jpg)"  # noqa: F541
    db.commit()
    assert editorial.review_risks(draft) == ["image_rights_unconfirmed"]
    assert api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"}).status_code == 409
    api.patch(f"/api/articles/{draft.id}", json={"image_rights_confirmed": True, "image_rights_url": url})
    assert api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"}).status_code == 200


def _upload(db, uid: str) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (600, 300), (40, 90, 140)).save(buf, "PNG")
    db.add(Upload(id=uid, filename="a.png", content_type="image/png", size=len(buf.getvalue()), data=buf.getvalue()))
    db.commit()


def test_upload_for_a_place_in_the_story(api, db, draft):  # noqa: F811
    _upload(db, "b" * 32)
    d = api.post(f"/api/articles/{draft.id}/images/upload", json={"upload_id": "b" * 32, "select": False}).json()
    assert d["image_url"] is None and d["image_candidates"][0]["url"].endswith("b" * 32)
    news_card.drop_uploads(db, [{"url": "/api/uploads/" + "b" * 32}], BODY)  # placed: kept
    assert db.get(Upload, "b" * 32) is not None


def test_pdf_shows_placed_pictures(api, db, draft):  # noqa: F811
    _upload(db, "b" * 32)
    assert [k for k, _ in pdf_export.blocks(BODY)] == ["p", "img", "p", "h", "p", "img"]
    draft.body_md = f"Text.\n\n{PIC2}\n\nMore."
    db.commit()
    r = api.get(f"/api/articles/{draft.id}/export?format=pdf")
    assert r.status_code == 200 and b"/Subtype /Image" in r.content


def test_polish_keeps_pictures(db, monkeypatch):
    seen = {}

    class Fake:
        def complete_json(self, task, system, user):
            seen["user"] = user
            return {"body_md": "One.\n\nTwo.\n\n## Next\n\nThree."}, "m"

    monkeypatch.setattr(writer, "get_router", lambda: Fake())
    from app.services.prompts_store import seed_defaults

    seed_defaults(db)
    out = writer.polish_body(db, BODY, "shorter")["body_md"]
    assert "![" not in seen["user"]
    assert out == f"One.\n\n{PIC}\n\nTwo.\n\n## Next\n\nThree.\n\n{PIC2}"


def test_rewrite_keeps_pictures_and_their_rights(api, db, fake_llm, two_stories):  # noqa: F811
    a, b = two_stories["a"], two_stories["b"]
    draft = api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).json()
    outlet = {"url": "https://img.test/lab.jpg", "credit": "Photo: Lab", "provider": "link", "safe": False}
    art = db.get(GeneratedArticle, draft["id"])
    art.image_candidates = [*(art.image_candidates or []), outlet]
    db.commit()
    placed = '![Lab](https://img.test/lab.jpg "Photo: Lab")'
    api.patch(f"/api/articles/{draft['id']}", json={"body_md": f"{placed}\n\n{draft['body_md']}"})
    api.patch(f"/api/articles/{draft['id']}", json={"image_rights_confirmed": True, "image_rights_url": outlet["url"]})
    r = api.post(f"/api/articles/{draft['id']}/regenerate", json={"tone": "brief"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["body_md"].startswith(placed) and d["body_md"].count("![") == 1
    kept = next(c for c in d["image_candidates"] if c["url"] == outlet["url"])
    assert kept["rights_confirmed"] and "![" not in fake_llm.writer_inputs[-1]
