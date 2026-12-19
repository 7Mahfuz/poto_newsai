"""Source photos shown by default with a rights caution, outlet credits, and the AI image remake."""

import base64
import io

import httpx
import pytest

from app.models import GeneratedArticle, Upload
from app.services import image_edit, images
from app.services.writer import default_image

SOURCE = {"url": "https://outlet.test/hero.jpg", "credit": "Photo: The Banner", "outlet": "The Banner",
          "link": "https://outlet.test/story", "provider": "source", "license": "Rights not confirmed", "safe": False}
STOCK = {"url": "https://images.test/stock.jpg", "credit": "Photo by Ann on Pexels", "provider": "pexels", "safe": True}


def _png(w=1200, h=800) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def draft(db):
    a = GeneratedArticle(headline="H", slug="h", body_md="Body.", image_url=SOURCE["url"], image_credit=SOURCE["credit"],
                         image_candidates=[STOCK, SOURCE])
    db.add(a)
    db.commit()
    return a


def test_outlet_photo_is_credited_by_name():
    c = images.source_candidate("https://www.wbal.test/a.jpg", "WBAL-TV", "https://www.wbal.test/news/1")
    assert c["credit"] == "Photo: WBAL-TV" and c["link"] == "https://www.wbal.test/news/1" and c["safe"] is False
    assert images.source_candidate("https://www.wbal.test/a.jpg", None, None)["credit"] == "Photo: wbal.test"


def test_outlet_photos_are_not_crowded_out(monkeypatch):
    monkeypatch.setattr(images, "get_settings", lambda: type("S", (), {"pexels_api_key": "k", "unsplash_access_key": "",
                                                                        "bot_contact": ""})())
    many = [{**STOCK, "url": f"https://images.test/{i}.jpg"} for i in range(3)]
    monkeypatch.setattr(images, "_pexels", lambda http, q, key: many)
    monkeypatch.setattr(images, "_openverse", lambda http, q: [])
    found = images.find_candidates(["a", "b", "c", "d"], [(SOURCE["url"], "The Banner", SOURCE["link"])])
    assert found[-1]["url"] == SOURCE["url"] and found[-1]["credit"] == "Photo: The Banner"


def test_default_image_prefers_editor_photo_then_outlet_then_free():
    upload = {"url": "https://api.test/api/uploads/x", "provider": "upload", "safe": True}
    assert default_image([STOCK, SOURCE, upload]) is upload
    assert default_image([STOCK, SOURCE]) is SOURCE
    # A stock photo shows nothing of the story: never chosen on its own. The news card is.
    assert default_image([STOCK]) is None
    card = {"url": "https://api.test/api/uploads/c", "provider": "card", "safe": True}
    assert default_image([STOCK, card]) is card
    assert default_image([STOCK, card, SOURCE]) is SOURCE
    assert default_image([]) is None


def test_approving_needs_rights_confirmed_or_override(api, draft):
    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"})
    assert r.status_code == 409 and "image_rights_unconfirmed" in r.json()["detail"]

    r = api.patch(f"/api/articles/{draft.id}", json={"image_rights_confirmed": True})
    assert r.status_code == 200
    chosen = next(c for c in r.json()["image_candidates"] if c["url"] == SOURCE["url"])
    assert chosen["rights_confirmed"] is True and chosen["rights_confirmed_by"] == "admin@test"
    assert api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"}).status_code == 200


def test_free_image_has_no_rights_warning(api, draft):
    api.patch(f"/api/articles/{draft.id}", json={"image_url": STOCK["url"], "image_credit": STOCK["credit"]})
    assert api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"}).status_code == 200


def test_remake_without_keys_explains_setup(api, draft, monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: False)
    r = api.post(f"/api/articles/{draft.id}/images/remake", json={"source_url": SOURCE["url"], "instruction": "make it night"})
    assert r.status_code == 503 and "CLOUDFLARE_ACCOUNT_ID" in r.json()["detail"]


def test_remake_only_photos_in_the_list(api, draft, monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: True)
    r = api.post(f"/api/articles/{draft.id}/images/remake", json={"source_url": "http://169.254.169.254/x", "instruction": "x y z"})
    assert r.status_code == 404


def test_remake_adds_credited_ai_image_and_keeps_caution(api, db, draft, monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: True)
    monkeypatch.setattr(image_edit, "download", lambda url: _png())
    seen = {}

    def fake_remake(data, instruction, text=None):
        seen["instruction"] = instruction
        return _png(64, 64), "image/png"

    monkeypatch.setattr(image_edit, "remake", fake_remake)
    r = api.post(f"/api/articles/{draft.id}/images/remake", json={"source_url": SOURCE["url"], "instruction": "make it dusk"})
    assert r.status_code == 200, r.text
    d = r.json()
    new = d["image_candidates"][0]
    assert d["image_url"] == new["url"] and "/api/uploads/" in new["url"]
    assert new["ai_edited"] is True and new["based_on"] == SOURCE["url"] and new["instruction"] == "make it dusk"
    assert new["credit"] == "AI-edited image · based on a photo by The Banner" and d["image_credit"] == new["credit"]
    assert new["safe"] is False  # still based on the outlet's photo
    assert db.query(Upload).count() == 1

    # A remake of the remake is read from the database (no download) and keeps the first photo's credit.
    monkeypatch.setattr(image_edit, "download", lambda url: pytest.fail("uploads must not be downloaded"))
    r = api.post(f"/api/articles/{draft.id}/images/remake", json={"source_url": new["url"], "instruction": "add rain"})
    assert r.status_code == 200, r.text
    again = r.json()["image_candidates"][0]
    assert again["credit"] == new["credit"] and again["based_on"] == SOURCE["url"]

    r = api.post(f"/api/articles/{draft.id}/review", json={"action": "approve"})
    assert r.status_code == 409 and "image_rights_unconfirmed" in r.json()["detail"]


def test_remake_error_is_readable(api, draft, monkeypatch):
    monkeypatch.setattr(image_edit, "available", lambda: True)
    monkeypatch.setattr(image_edit, "download", lambda url: _png())

    def boom(data, instruction, text=None):
        raise image_edit.ImageEditError("The free daily AI image limit is used up.")

    monkeypatch.setattr(image_edit, "remake", boom)
    r = api.post(f"/api/articles/{draft.id}/images/remake", json={"source_url": SOURCE["url"], "instruction": "make it dusk"})
    assert r.status_code == 502 and "daily" in r.json()["detail"]


# ---- Cloudflare Workers AI call ----------------------------------------------------------------------------


@pytest.fixture
def cf(monkeypatch):
    s = image_edit.get_settings()
    monkeypatch.setattr(s, "cloudflare_account_id", "acct")
    monkeypatch.setattr(s, "cloudflare_api_token", "tok")
    monkeypatch.setattr(s, "cloudflare_accounts", "")
    monkeypatch.setattr(image_edit, "_pool_cache", None)  # fresh rotation state per test
    calls = []

    def respond(handler):
        def post(url, **kw):
            calls.append((url, kw))
            return handler(httpx.Request("POST", url, headers=kw.get("headers")))
        monkeypatch.setattr(image_edit.httpx, "post", post)

    return respond, calls


def _ok(req):
    return httpx.Response(200, json={"result": {"image": base64.b64encode(_png(16, 16)).decode()}, "success": True}, request=req)


def _account(req):
    return req.url.path.split("/accounts/")[1].split("/")[0]


def test_remake_sends_photo_and_reads_base64(cf):
    respond, calls = cf
    out = _png(32, 32)
    respond(lambda req: httpx.Response(200, json={"result": {"image": base64.b64encode(out).decode()}, "success": True}, request=req))
    img, ctype = image_edit.remake(_png(1600, 900), "make it night")
    assert img == out and ctype == "image/png"
    url, kw = calls[0]
    assert url == "https://api.cloudflare.com/client/v4/accounts/acct/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
    assert kw["headers"]["Authorization"] == "Bearer tok"
    assert "make it night" in kw["data"]["prompt"]
    assert (kw["data"]["width"], kw["data"]["height"]) == ("1024", "576")  # same shape as the original
    from PIL import Image

    sent = Image.open(io.BytesIO(kw["files"]["input_image_0"][1]))
    assert max(sent.size) == image_edit.INPUT_SIDE  # shrunk before sending


def test_remake_daily_limit_message(cf):
    respond, _ = cf
    respond(lambda req: httpx.Response(429, json={"success": False, "errors": [{"message": "daily free allocation of neurons exceeded"}]}, request=req))
    with pytest.raises(image_edit.ImageEditError, match="daily"):
        image_edit.remake(_png(), "make it night")


def test_remake_bad_token_message(cf):
    respond, _ = cf
    respond(lambda req: httpx.Response(401, json={"success": False, "errors": [{"message": "Authentication error"}]}, request=req))
    with pytest.raises(image_edit.ImageEditError, match="CLOUDFLARE_API_TOKEN"):
        image_edit.remake(_png(), "make it night")


def test_not_a_picture():
    with pytest.raises(image_edit.ImageEditError, match="isn't a picture"):
        image_edit.prepare(b"<html>nope</html>")


# ---- Several Cloudflare accounts -------------------------------------------------------------------------


def test_accounts_parsed_single_first_without_duplicates(monkeypatch):
    s = image_edit.get_settings()
    monkeypatch.setattr(s, "cloudflare_account_id", "a1")
    monkeypatch.setattr(s, "cloudflare_api_token", "t1")
    monkeypatch.setattr(s, "cloudflare_accounts", " a2:t2 ,a1:t1,broken,a3:t3\n:nope")
    assert s.cloudflare_pairs == [("a1", "t1"), ("a2", "t2"), ("a3", "t3")]
    monkeypatch.setattr(s, "cloudflare_account_id", "")
    monkeypatch.setattr(s, "cloudflare_api_token", "")
    assert s.cloudflare_pairs == [("a2", "t2"), ("a1", "t1"), ("a3", "t3")]  # only the list works too


def test_accounts_accept_other_separators(monkeypatch):
    """Render's env form refuses ':', so '|', '/', '=' and a space work too."""
    s = image_edit.get_settings()
    monkeypatch.setattr(s, "cloudflare_account_id", "")
    monkeypatch.setattr(s, "cloudflare_api_token", "")
    monkeypatch.setattr(s, "cloudflare_accounts", "a1|t_1-x,a2 / t2,a3=t3,a4 t4,a5.cfut_t5-y")
    assert s.cloudflare_pairs == [("a1", "t_1-x"), ("a2", "t2"), ("a3", "t3"), ("a4", "t4"), ("a5", "cfut_t5-y")]


def test_expired_token_moves_to_next_account_and_rests(cf, monkeypatch):
    respond, calls = cf
    monkeypatch.setattr(image_edit.get_settings(), "cloudflare_accounts", "acct2:tok2")

    def handler(req):
        if _account(req) == "acct":
            return httpx.Response(401, json={"success": False, "errors": [{"message": "Invalid API Token"}]}, request=req)
        return _ok(req)

    respond(handler)
    image_edit.remake(_png(), "make it night")
    assert [_account(httpx.Request("POST", u)) for u, _ in calls] == ["acct", "acct2"]
    assert calls[1][1]["headers"]["Authorization"] == "Bearer tok2"

    calls.clear()
    image_edit.remake(_png(), "make it night")  # the refused account is resting: straight to the second
    assert [_account(httpx.Request("POST", u)) for u, _ in calls] == ["acct2"]

    status = image_edit.pool_status()
    assert [st["key"] for st in status] == ["acct#1", "acct#2"]
    assert status[0]["cooling_down_s"] > 3600 and status[1]["cooling_down_s"] == 0
    assert "tok" not in str(status) and "acct2" not in str(status)  # never shows ids or tokens


def test_daily_limit_rests_until_utc_midnight(cf, monkeypatch):
    respond, calls = cf
    monkeypatch.setattr(image_edit.get_settings(), "cloudflare_accounts", "acct2:tok2")

    def handler(req):
        if _account(req) == "acct":
            return httpx.Response(429, json={"success": False, "errors": [{"message": "daily free allocation of neurons exceeded"}]}, request=req)
        return _ok(req)

    respond(handler)
    image_edit.remake(_png(), "x y z")
    rest = image_edit.pool_status()[0]["cooling_down_s"]
    assert 60 <= rest <= 24 * 3600 + 60


def test_all_accounts_used_up_says_so(cf, monkeypatch):
    respond, calls = cf
    monkeypatch.setattr(image_edit.get_settings(), "cloudflare_accounts", "acct2:tok2")
    respond(lambda req: httpx.Response(429, json={"success": False, "errors": [{"message": "neurons exceeded"}]}, request=req))
    with pytest.raises(image_edit.ImageEditError, match="All 2 Cloudflare accounts used up the free daily"):
        image_edit.remake(_png(), "x y z")
    assert len(calls) == 2

    calls.clear()  # both resting now: answer at once, without calling Cloudflare
    with pytest.raises(image_edit.ImageEditError, match="All 2 Cloudflare accounts"):
        image_edit.remake(_png(), "x y z")
    assert calls == []


def test_other_errors_do_not_rotate(cf, monkeypatch):
    respond, calls = cf
    monkeypatch.setattr(image_edit.get_settings(), "cloudflare_accounts", "acct2:tok2")
    respond(lambda req: httpx.Response(500, json={"success": False, "errors": [{"message": "model crashed"}]}, request=req))
    with pytest.raises(image_edit.ImageEditError, match="model crashed"):
        image_edit.remake(_png(), "x y z")
    assert len(calls) == 1  # a model failure isn't the account's fault


def test_settings_lists_cloudflare_accounts(api, cf, monkeypatch):
    monkeypatch.setattr(image_edit.get_settings(), "cloudflare_accounts", "acct2:tok2")
    d = api.get("/api/settings/config").json()
    assert d["keys"]["ai_image_edit"] is True and d["key_counts"]["cloudflare"] == 2
    assert [k["key"] for k in d["key_usage"]["cloudflare"]] == ["acct#1", "acct#2"]
