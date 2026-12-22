"""The same post on an organization's LinkedIn and Facebook pages is one story (drafts 533 and 534 were the same
TEDCO DefTech post, written twice), and a Facebook post's picture is the picture, not its page on facebook.com."""

from datetime import timedelta

from app.models import DeskItem
from app.services import social_posts
from tests.test_post_links import POST, PROGRAM_TEXT, PROGRAM_URL, REPORT_URL  # noqa: F401
from tests.test_social_posts import NOW, _fake_pages, _write, apify, li_post  # noqa: F401 - apify is a fixture

FB_TEXT = POST.replace("https://lnkd.in/e8G8u8fY", REPORT_URL).replace("https://lnkd.in/e5HHb7Vx", PROGRAM_URL)
PICTURE = "https://scontent-iad3-2.xx.fbcdn.net/v/t39.30808-6/936889441_n.jpg?stp=dst-jpg&oe=6B2DD92D"


def fb_post(text=FB_TEXT, when=NOW - timedelta(seconds=19), pid="pfbid0js"):
    """What Apify's Facebook reader gives (its media as read for TEDCO's DefTech post, 2026-12-20)."""
    return {
        "url": f"https://www.facebook.com/MDTEDCO/posts/{pid}", "text": text, "time": when.isoformat(),
        "inputUrl": "https://www.facebook.com/MDTEDCO", "pageName": "MDTEDCO", "link": REPORT_URL,
        "media": [{"thumbnail": PICTURE, "__typename": "Photo", "photo_image": {"uri": PICTURE, "height": 526, "width": 526},
                   "url": "https://www.facebook.com/photo/?fbid=1812891447505116&set=a.516498810477726",
                   "id": "1812891447505116"}],
    }


def _posts(db, *items):
    pages = social_posts.pages(db)
    out = []
    for it in items:
        post = (social_posts.from_facebook(it, pages["facebook"]) if "inputUrl" in it
                else social_posts.from_linkedin(it, pages["linkedin"]))
        assert post is not None
        out.append(post)
    return out


def test_a_facebook_post_keeps_the_picture_not_the_photo_page(db):
    post, = _posts(db, fb_post())
    assert post["image_url"] == PICTURE
    assert post["images"] == [PICTURE]
    # Only a link to the photo's page: no picture rather than a broken one.
    bare = fb_post()
    bare["media"] = [{"url": "https://www.facebook.com/photo/?fbid=1", "id": "1"}]
    assert _posts(db, bare)[0]["image_url"] is None


def test_the_same_post_on_linkedin_and_facebook_is_one_story(db):
    li = li_post(7538258310366576640, POST, NOW)
    stats, to_write = social_posts.store(db, _posts(db, fb_post(), li), NOW)
    assert (stats["new"], stats["merged"]) == (1, 1)
    items = {d.channel: d for d in db.query(DeskItem)}
    fb, linked = items["facebook"], items["linkedin"]
    assert to_write == [fb.id] and fb.status == "queued"  # the earlier post carries the story
    assert linked.status == "duplicate" and linked.extra["merged_into"] == fb.id
    assert [n["url"] for n in fb.extra["social_posts"]] == [li["linkedinUrl"]]


def test_the_story_is_written_from_both_posts_their_links_and_both_photos(db, monkeypatch):
    li = li_post(7538258310366576640, POST, NOW)
    social_posts.store(db, _posts(db, fb_post(), li), NOW)
    fb = db.query(DeskItem).filter_by(channel="facebook").one()
    tried: list[str] = []
    _fake_pages(monkeypatch, {REPORT_URL: ("[Page 1]\nDefTech Program Impact Report. 49 member companies. " * 20, NOW),
                              PROGRAM_URL: (PROGRAM_TEXT, NOW)}, tried)
    used = _write(db, monkeypatch, fb)
    urls = [s.url for s in used["sources"]]
    assert fb.url in urls and li["linkedinUrl"] in urls  # both posts
    assert REPORT_URL in urls and tried.count(REPORT_URL) == 1  # each shared link read once
    photos = {s.image_url for s in used["sources"] if s.image_url}
    assert PICTURE in photos and "https://media.licdn.com/img.jpg" in photos


def test_different_posts_of_one_organization_stay_separate_stories(db):
    other = ("Join TEDCO this Friday for an informational webinar on the Pava LaPere Innovation Acceleration Grant "
             "Program: eligibility, deadlines and how to apply, with time for questions from founders.")
    stats, _ = social_posts.store(db, _posts(db, fb_post(), li_post(7538258310366576641, other, NOW)), NOW)
    assert (stats["new"], stats["merged"]) == (2, 0)


def test_same_post_needs_most_words_in_common_and_enough_of_them():
    assert social_posts.same_post(POST, FB_TEXT)  # only the links differ
    assert not social_posts.same_post("Happy holidays from TEDCO!", "Happy holidays from TEDCO! https://x.co")
    assert not social_posts.same_post(POST, POST.split("Through")[0] + " Our new Builder Fund round opens next week "
                                      "for Maryland founders in Baltimore, Columbia and Rockville; apply online today.")
