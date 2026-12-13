"""Free pictures: public figures' portraits, Openverse, licence rules, and exact text on a picture."""

import io

import pytest
from PIL import Image

from app.models import GeneratedArticle, Prompt
from app.services import images, photo_text, prompts_store


def _jpeg(w=600, h=400) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 90, 160)).save(buf, "JPEG")
    return buf.getvalue()


def _settings(**kw):
    base = {"pexels_api_key": "", "unsplash_access_key": "k", "bot_contact": ""}
    return type("S", (), {**base, **kw})()


# ---- Licences ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("lic, nd, sa", [
    ("CC BY-ND 4.0", True, False), ("CC BY-NC-ND 3.0", True, False), ("CC BY-SA 2.0", False, True),
    ("CC BY 2.0", False, False), ("CC0", False, False), ("Public domain", False, False),
    ("Unsplash License", False, False), ("Creative Commons Attribution-NoDerivs", True, False), (None, False, False),
])
def test_licence_rules(lic, nd, sa):
    assert images.no_derivatives(lic) is nd and images.share_alike(lic) is sa


# ---- Search -----------------------------------------------------------------------------------------------------


PORTRAIT = {"url": "https://raw.test/V000128.jpg", "credit": "Official portrait", "provider": "congress", "safe": True,
            "person": "Chris Van Hollen"}


def _stub_libraries(monkeypatch, portraits):
    monkeypatch.setattr(images, "get_settings", lambda: _settings())
    monkeypatch.setattr(images, "_portraits", lambda http, name, wm: portraits.get(name, []))
    monkeypatch.setattr(images, "_unsplash", lambda http, q, key: [{"url": f"https://unsplash.test/{q}.jpg", "safe": True}])
    monkeypatch.setattr(images, "_openverse", lambda http, q: [{"url": f"https://openverse.test/{q}.jpg", "safe": True}])
    monkeypatch.setattr(images, "_wikimedia", lambda http, q: pytest.fail("Commons needs BOT_CONTACT"))


def test_a_person_search_shows_their_portrait_first_and_no_stock_strangers(monkeypatch):
    _stub_libraries(monkeypatch, {"Chris Van Hollen": [PORTRAIT]})
    found = images.find_candidates(["Chris Van Hollen"], [("https://outlet.test/a.jpg", "WBAL", None)], ["Chris Van Hollen"])
    assert [c["url"] for c in found] == [
        PORTRAIT["url"], "https://openverse.test/Chris Van Hollen.jpg", "https://outlet.test/a.jpg"]


def test_a_place_search_keeps_stock_photos(monkeypatch):
    _stub_libraries(monkeypatch, {})
    found = images.find_candidates(["Baltimore harbor"], [], ["Baltimore harbor"])
    assert [c["url"] for c in found] == ["https://unsplash.test/Baltimore harbor.jpg", "https://openverse.test/Baltimore harbor.jpg"]


def test_every_library_gets_a_turn_before_the_cut(monkeypatch):
    monkeypatch.setattr(images, "get_settings", lambda: _settings(bot_contact="https://wiki.test/User:Me"))
    for name in ("_unsplash", "_openverse", "_wikimedia"):
        tag = name.strip("_")
        monkeypatch.setattr(images, name, lambda http, q, *key, tag=tag: [{"url": f"https://{tag}.test/{i}.jpg"} for i in range(4)])
    found = images.find_candidates(["harbor"], [])
    assert len(found) == images.MAX_FREE
    assert [c["url"].split("//")[1].split(".")[0] for c in found[:3]] == ["unsplash", "openverse", "wikimedia"]
    assert sum("wikimedia" in c["url"] for c in found) >= 2


def test_one_library_failing_keeps_the_others(monkeypatch):
    _stub_libraries(monkeypatch, {})

    def broken(http, q, key):
        raise RuntimeError("down")

    monkeypatch.setattr(images, "_unsplash", broken)
    assert [c["url"] for c in images.find_candidates(["harbor"], [])] == ["https://openverse.test/harbor.jpg"]


class FakeHttp:
    """Answers by URL; records the calls."""

    def __init__(self, answers: dict):
        self.answers, self.calls = answers, []

    def _resp(self, url, params=None):
        self.calls.append((url, params))
        key = (params or {}).get("action") or url
        data, status = self.answers.get(key, ({}, 404))
        return type("R", (), {"status_code": status, "json": lambda self: data,
                              "raise_for_status": lambda self: None})()

    def get(self, url, params=None):
        return self._resp(url, params)

    def head(self, url):
        return self._resp(url)


def test_congress_members_are_found_by_full_or_nick_name_without_wikimedia(monkeypatch):
    monkeypatch.setattr(images, "_congress", {"at": 0.0, "by_name": {}})
    http = FakeHttp({
        images.CONGRESS_LIST: ([{"id": {"bioguide": "V000128"},
                                 "name": {"first": "Christopher", "last": "Van Hollen", "nickname": "Chris",
                                          "official_full": "Chris Van Hollen"},
                                 "terms": [{"type": "sen", "state": "MD", "party": "Democrat"}]}], 200),
        images.CONGRESS_PHOTO.format(size="450x550", bioguide="V000128"): ({}, 200),
    })
    [c] = images._portraits(http, "chris van hollen", wikimedia=False)
    assert c["provider"] == "congress" and c["safe"] and c["person"] == "Chris Van Hollen"
    assert c["person_about"] == "U.S. Senator from MD (Democrat)" and "public domain" in c["credit"]
    assert images._portraits(http, "Christopher Van Hollen", wikimedia=False)[0]["url"] == c["url"]
    assert not any("wikidata" in u for u, _ in http.calls)


def test_wikidata_keeps_only_people_with_exactly_that_name():
    http = FakeHttp({
        "wbsearchentities": ({"search": [
            {"id": "Q1", "match": {"text": "Wes Moore"}},  # the governor
            {"id": "Q2", "match": {"text": "Wes Moore"}},  # a disambiguation page, not a person
            {"id": "Q3", "match": {"text": "Wes Moore Foundation"}},
        ]}, 200),
        "wbgetentities": ({"entities": {
            "Q1": {"labels": {"en": {"value": "Wes Moore"}}, "descriptions": {"en": {"value": "American politician"}},
                   "claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                              "P18": [{"mainsnak": {"datavalue": {"value": "Wes Moore portrait.jpg"}}}]}},
            "Q2": {"claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q4167410"}}}}]}},
        }}, 200),
    })
    [p] = images._find_people(http, "Wes Moore")
    assert p["qid"] == "Q1" and p["files"] == ["Wes Moore portrait.jpg"] and p["about"] == "American politician"
    assert images._find_people(http, "Moore") == []  # one word could be anyone


# ---- Text on a picture ------------------------------------------------------------------------------------------


def test_render_draws_text_on_a_1200_wide_jpeg():
    out = photo_text.render(_jpeg(), "Port of Baltimore traffic climbs", "bottom", "Nesster / Flickr (CC BY-SA 2.0)")
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG" and img.width == 1200 and img.height == 800
    assert img.getpixel((600, 790)) != (30, 90, 160)  # the band darkened the bottom
    assert img.getpixel((600, 400)) == pytest.approx((30, 90, 160), abs=6)  # the middle is untouched


def test_render_refuses_a_text_too_long_to_fit():
    with pytest.raises(photo_text.PhotoTextError, match="too long"):
        photo_text.render(_jpeg(), "word " * 120)


def test_credit_on_the_picture_names_the_licence_once():
    assert photo_text.credit_for({"credit": "Photo by Ann on Unsplash", "license": "Unsplash License", "safe": True}) == \
        "Photo by Ann on Unsplash (Unsplash License)"
    assert photo_text.credit_for({"credit": "Nesster / Flickr (CC BY-SA 2.0)", "license": "CC BY-SA 2.0", "safe": True}) == \
        "Nesster / Flickr (CC BY-SA 2.0)"
    assert photo_text.credit_for({"credit": "Photo: The Banner", "license": "Rights not confirmed", "safe": False}) == \
        "Photo: The Banner"


FREE = {"url": "https://flickr.test/harbor.jpg", "credit": "Nesster / Flickr (CC BY-SA 2.0)", "license": "CC BY-SA 2.0",
        "provider": "openverse", "safe": True, "link": "https://flickr.test/page"}
ND = {"url": "https://flickr.test/nd.jpg", "credit": "Ann / Flickr (CC BY-ND 2.0)", "license": "CC BY-ND 2.0",
      "provider": "openverse", "safe": True}
OUTLET = {"url": "https://outlet.test/hero.jpg", "credit": "Photo: The Banner", "outlet": "The Banner",
          "provider": "source", "license": "Rights not confirmed", "safe": False}


@pytest.fixture
def draft(db):
    a = GeneratedArticle(headline="H", slug="h", body_md="Body.", image_url=FREE["url"], image_credit=FREE["credit"],
                         image_candidates=[FREE, ND, OUTLET])
    db.add(a)
    db.commit()
    return a


@pytest.fixture
def downloads(monkeypatch):
    from app.services import daily_desk

    got = []
    monkeypatch.setattr(daily_desk.image_edit, "download", lambda url: got.append(url) or _jpeg())
    return got


def test_adding_text_makes_a_credited_copy_and_selects_it(api, draft, downloads):
    r = api.post(f"/api/articles/{draft.id}/images/text",
                 json={"source_url": FREE["url"], "text": "Port traffic climbs", "position": "top"})
    assert r.status_code == 200, r.text
    d = r.json()
    new = d["image_candidates"][0]
    assert d["image_url"] == new["url"] and "/api/uploads/" in new["url"]
    assert new["credit"] == "Nesster / Flickr (CC BY-SA 2.0) · text added" and new["license"] == "CC BY-SA 2.0"
    assert new["safe"] is True and new["text_added"] == "Port traffic climbs" and new["text_base"] == FREE["url"]
    assert FREE["url"] in [c["url"] for c in d["image_candidates"]]  # the original stays
    assert api.get("/api/" + new["url"].split("/api/", 1)[1]).status_code == 200  # stored with the uploads

    # New text replaces the old: it is drawn on the original photo again, and the credit doesn't grow.
    r = api.post(f"/api/articles/{draft.id}/images/text", json={"source_url": new["url"], "text": "Second try"})
    again = r.json()["image_candidates"][0]
    assert downloads == [FREE["url"], FREE["url"]]
    assert again["credit"] == "Nesster / Flickr (CC BY-SA 2.0) · text added" and again["text_base"] == FREE["url"]


def test_no_derivatives_licence_refuses_text(api, draft, downloads):
    r = api.post(f"/api/articles/{draft.id}/images/text", json={"source_url": ND["url"], "text": "Hello"})
    assert r.status_code == 409 and "doesn't allow changed versions" in r.json()["detail"]
    assert downloads == []


def test_text_on_an_outlet_photo_keeps_the_rights_check(api, draft, downloads):
    r = api.post(f"/api/articles/{draft.id}/images/text", json={"source_url": OUTLET["url"], "text": "Hello"})
    new = r.json()["image_candidates"][0]
    assert new["safe"] is False and new["outlet"] == "The Banner"


def test_text_needs_a_picture_from_the_list(api, draft):
    r = api.post(f"/api/articles/{draft.id}/images/text", json={"source_url": "https://elsewhere.test/x.jpg", "text": "Hi"})
    assert r.status_code == 404


def test_draft_images_look_up_only_people_the_article_names(db, monkeypatch):
    from app.services import writer

    router = type("R", (), {"complete_json": lambda self, route, system, user: (
        {"queries": ["harbor cranes"], "people": ["Wes Moore", "Elon Musk"]}, "fake")})()
    monkeypatch.setattr(writer, "get_router", lambda: router)
    seen = {}
    monkeypatch.setattr(writer.images, "find_candidates",
                        lambda q, refs, people=(): seen.update(q=q, people=people) or [])
    writer.image_candidates(db, {"headline": "Gov. Wes Moore opens port terminal", "summary": "", "tags": ["port"],
                                 "body_md": "Moore spoke."}, [])
    assert seen == {"q": ["harbor cranes"], "people": ["Wes Moore"]}


# ---- The image-keywords prompt ----------------------------------------------------------------------------------


def test_an_unedited_old_image_prompt_moves_to_the_new_default(db):
    [old] = prompts_store.PREVIOUS_DEFAULTS["image_keywords"]
    db.add(Prompt(key="image_keywords", version=1, system=old, active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    active = prompts_store.get_active(db, "image_keywords")
    assert active.version == 2 and '"people"' in active.system
    prompts_store.seed_defaults(db)  # idempotent
    assert prompts_store.get_active(db, "image_keywords").version == 2


def test_an_edited_image_prompt_is_left_alone(db):
    db.add(Prompt(key="image_keywords", version=3, system="Our own prompt", active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    assert prompts_store.get_active(db, "image_keywords").system == "Our own prompt"
