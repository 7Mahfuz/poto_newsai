import io
import os

from PIL import Image

from app.services import pdf_export
from tests.test_review_tools import published  # noqa: F401  (fixture)

BODY = (
    "*Updated: the governor signed the budget on Friday.*\n\n"
    "Maryland’s schools will get “more money” next year — a 4% increase, "
    "[according to](https://example.org) state officials…\n\n"
    "## What changes\n\n"
    "- Three new bus lines\n"
    "- **Longer** evening service\n\n"
    "> “It’s a relief,” said a teacher.\n\n"
    "Café owners in Baltimore welcomed it. Unknown script: 中文."
)


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1200, 600), (40, 90, 140)).save(buf, "PNG")
    return buf.getvalue()


def test_text_helpers():
    assert pdf_export.clean("“Hi” — it’s…") == '"Hi" - it\'s...'
    assert pdf_export.clean("中") == "?"  # outside Latin-1: replaced, never an error
    assert pdf_export.inline_md("see *this* and **that** [link](https://x.test)") == "see __this__ and **that** link"
    assert [k for k, _ in pdf_export.blocks(BODY)] == ["p", "p", "h", "li", "li", "quote", "p"]


def test_portrait_photo_is_capped(db, published):  # noqa: F811
    buf = io.BytesIO()
    Image.new("RGB", (600, 1800), (200, 60, 40)).save(buf, "PNG")
    pdf = pdf_export.article_pdf(published["article"], image_bytes=buf.getvalue())
    assert pdf.startswith(b"%PDF")


def test_article_pdf_renders(db, published):  # noqa: F811
    a = published["article"]
    a.body_md, a.dek, a.category = BODY, "Lawmakers’ plan adds four percent", "Politics"
    db.commit()
    pdf = pdf_export.article_pdf(a, image_bytes=_png())
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    if out := os.environ.get("PDF_SAMPLE_OUT"):  # for eyeballing the layout
        open(out, "wb").write(pdf)


def test_export_endpoint_returns_a_pdf_download(api, published, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pdf_export, "_image", lambda url: None)  # no network in tests
    r = api.get(f"/api/articles/{published['article'].id}/export?format=pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith('attachment; filename="budget-passes-')
    assert r.content.startswith(b"%PDF")
