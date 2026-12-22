"""Optional lettering on AI pictures: no text by default, the editor's exact words when asked."""

from app.services import image_edit


class _Settings:
    cloudflare_pairs = [("acct", "tok")]
    image_gen_model = "@cf/black-forest-labs/flux-1-schnell"
    image_edit_model = "@cf/black-forest-labs/flux-2-klein-4b"


def _capture(monkeypatch):
    sent = {}
    monkeypatch.setattr(image_edit, "get_settings", lambda: _Settings())
    monkeypatch.setattr(image_edit, "_pool_cache", None)

    class R:
        status_code = 200
        headers = {"content-type": "image/png"}
        content = b"\x89PNG..."

    def post(url, **kw):
        sent["url"] = url
        sent["prompt"] = (kw.get("json") or {}).get("prompt") or (kw.get("files") or kw.get("data") or {}).get("prompt")
        if isinstance(sent["prompt"], tuple):
            sent["prompt"] = sent["prompt"][1]
        return R()

    monkeypatch.setattr(image_edit.httpx, "post", post)
    return sent


def test_no_text_by_default(monkeypatch):
    sent = _capture(monkeypatch)
    image_edit.generate("Baltimore harbor at dawn")
    assert "No text" in sent["prompt"]
    assert "flux-1-schnell" in sent["url"]


def test_text_is_lettered_with_the_flux2_model(monkeypatch):
    sent = _capture(monkeypatch)
    image_edit.generate("Baltimore harbor at dawn", text='Tech "Week" 2026')
    assert 'the text "Tech Week 2026"' in sent["prompt"]
    assert "No other text" in sent["prompt"]
    assert "flux-2-klein" in sent["url"]


def test_clean_text_is_one_short_line():
    assert image_edit.clean_text("  a\n b  ") == "a b"
    assert len(image_edit.clean_text("x" * 200)) == image_edit.MAX_TEXT
    assert image_edit.clean_text(None) == ""


def test_design_adds_a_border_or_layout_to_the_prompt(monkeypatch):
    sent = _capture(monkeypatch)
    image_edit.generate("Baltimore harbor at dawn", design="frame")
    assert "white border" in sent["prompt"] and "No text" in sent["prompt"]
    image_edit.generate("Baltimore harbor at dawn", design="nonsense")  # unknown: the plain prompt
    assert "border" not in sent["prompt"] and ". . " not in sent["prompt"]
