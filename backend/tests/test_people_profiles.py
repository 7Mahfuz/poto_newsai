"""People a post names are read from their LinkedIn profiles, and the story says who they are (draft 532: TEDCO's
short post congratulating its intern Maya Fisher; the client's editor wrote the story from the post and her profile)."""

import httpx

from app.config import get_settings
from app.models import DeskItem, RawArticle
from app.services import social_posts
from app.services.fetch import linkedin_profiles
from tests.test_social_posts import NOW, _write, apify, li_post  # noqa: F401 - apify is a fixture

REAL_PUBLIC_PAGE = linkedin_profiles.from_public_page  # conftest stubs it out for every test
ACTOR = "harvestapi~linkedin-profile-scraper"
MENTION = "https://www.linkedin.com/in/ACoAAGea64wBlH195wz0j2b1dbw8B6cVJcM_stc"
PUBLIC = "https://www.linkedin.com/in/mayafisherms"
POST = ("Congratulations to TEDCO’s Marketing and Communications Intern, Maya Fisher, on earning her Master of "
        "Science in Strategic Communications from the University of Maryland Global Campus! 🎓\n \nWe are proud to "
        "celebrate this exciting milestone and recognize her dedication, hard work, and commitment to professional growth")


def maya_post():
    """What Apify's LinkedIn post reader gave for the post (2026-12-21)."""
    item = li_post(7539719910805913601, POST, NOW)
    item["contentAttributes"] = [{"start": 64, "length": 11, "type": "PROFILE_MENTION", "hyperlink": MENTION, "textLink": None,
                                  "profile": {"id": MENTION.rsplit("/", 1)[1], "firstName": "Maya", "lastName": "Fisher",
                                              "linkedinUrl": MENTION, "publicIdentifier": None}}]
    return item


def maya_profile():
    """What Apify's profile reader gave for her (2026-12-22), shortened."""
    return {
        "id": MENTION.rsplit("/", 1)[1], "publicIdentifier": "mayafisherms", "linkedinUrl": PUBLIC,
        "firstName": "Maya", "lastName": "Fisher", "emails": ["maya@example.com"],
        "headline": "Communications & Public Relations Professional | Correspondence, Stakeholder Coordination & "
                    "Compliance- Aware Messaging | M.S. Strategic Communications",
        "location": {"linkedinText": "College Park, Maryland, United States"},
        "about": "I am a strategic communications professional passionate about connecting with people through clear, "
                 "engaging, and meaningful communication. My background in education has strengthened my ability to "
                 "build relationships, manage diverse audiences, and translate complex information.",
        "experience": [{"position": "Marketing Intern", "companyName": "TEDCO", "duration": "1 yr",
                        "description": "1. Edit press releases and website content\n1. Drafted the script for the "
                                       "organization's Entrepreneurs Expo",
                        "startDate": {"text": "2026"}, "endDate": {"text": "Present"}}],
        "education": [{"schoolName": "University of Maryland Global Campus", "degree": "Master's Degree",
                       "fieldOfStudy": "Business/Corporate Communications", "period": "Aug 2024 - May 2026"}],
        "topSkills": ["Microsoft PowerPoint", "Storytelling", "Brand Development"],
        "originalQuery": {"url": MENTION},
    }


def _stored(db, item=None):
    posts = [social_posts.from_linkedin(item or maya_post(), social_posts.pages(db)["linkedin"])]
    stats, to_write = social_posts.store(db, posts, NOW)
    return db.query(DeskItem).filter(DeskItem.channel == "linkedin").one(), stats, to_write


def test_a_post_keeps_the_people_it_names(db):
    item, stats, to_write = _stored(db)
    assert item.extra["post"]["people"] == [{"name": "Maya Fisher", "url": MENTION}]
    assert to_write == [item.id] and item.status == "queued"


def test_a_short_post_naming_someone_is_written_with_their_profile(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers[ACTOR] = [maya_profile()]
    item, _, _ = _stored(db)
    used = _write(db, monkeypatch, item)

    profile = next(s for s in used["sources"] if s.url == PUBLIC)
    assert "Marketing Intern, TEDCO" in profile.text and "about connecting with people" in profile.text
    # The school the post names: the post says which degree it is (the profile words it differently).
    assert "Business/Corporate Communications" not in profile.text
    assert "maya@example.com" not in profile.text  # never contact details
    run, = [c for c in calls if c["actor"] == ACTOR]
    assert run["body"]["urls"] == [MENTION] and "no email" in run["body"]["profileScraperMode"]
    # The post is the news, the profile says who she is: a short story, not a 120-word brief.
    assert social_posts.PEOPLE_BRIEF_NOTE in used["note"] and social_posts.POST_ONLY_NOTE not in used["note"]
    assert f"SOURCE {profile.id} is the public professional profile" in used["note"]
    row, = [r for r in used["gen"].fact_check["source_check"]["post_links"] if r["outcome"] == "person"]
    assert row["url"] == PUBLIC and row["title"].startswith("Maya Fisher: Communications")
    db.expire_all()
    assert db.get(DeskItem, item.id).extra["post"]["people"][0]["read_url"] == PUBLIC


def test_a_profile_is_read_once(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers[ACTOR] = [maya_profile()]
    item, _, _ = _stored(db)
    social_posts.people_pages(db, item, dict(item.extra["post"]))
    db.commit()
    db.expire_all()
    item = db.get(DeskItem, item.id)
    again, rows = social_posts.people_pages(db, item, dict(item.extra["post"]))
    assert [r.url for r in again] == [PUBLIC] and rows[0]["outcome"] == "person"
    assert len([c for c in calls if c["actor"] == ACTOR]) == 1


def test_a_post_stored_before_people_were_kept_finds_them_on_its_public_page(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers[ACTOR] = [maya_profile()]
    item, _, _ = _stored(db)
    note = {k: v for k, v in item.extra["post"].items() if k != "people"}
    item.extra = {**item.extra, "post": note}
    db.commit()
    monkeypatch.setattr(linkedin_profiles, "from_public_page", lambda url: [{"name": "Maya Fisher", "url": PUBLIC}])
    profiles, _ = social_posts.people_pages(db, item, dict(note))
    assert [r.url for r in profiles] == [PUBLIC]
    assert item.extra["post"]["people"] == [{"name": "Maya Fisher", "url": PUBLIC, "read_url": PUBLIC}]


def test_public_page_mentions_are_the_posts_own_not_its_commenters(monkeypatch):
    page = """<p class="attributed-text-segment-list__content">Congratulations to TEDCO’s Intern,
      <a class="link" href="https://www.linkedin.com/in/mayafisherms?trk=public_post-text" data-x="1">Maya Fisher</a>, on ...</p>
      <a href="https://www.linkedin.com/in/cassandrahaber?trk=public_post_comment_actor-name">Cassandra Haber</a>"""
    url = "https://www.linkedin.com/posts/tedcomd_congratulations-activity-7539719910805913601-nsCv"
    monkeypatch.setattr("app.services.fetch.http.client", lambda: httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=page))))
    assert REAL_PUBLIC_PAGE(url) == [{"name": "Maya Fisher", "url": PUBLIC}]
    # LinkedIn asks for a sign-in (its authwall): unknown, tried again next time.
    monkeypatch.setattr("app.services.fetch.http.client", lambda: httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text="Sign in") if "authwall" in str(r.url)
        else httpx.Response(302, headers={"location": "https://www.linkedin.com/authwall?x=1"}))))
    assert REAL_PUBLIC_PAGE(url) is None


def test_profiles_off_reads_nothing_and_says_why(db, apify, monkeypatch):
    calls, answers, _ = apify
    monkeypatch.setattr(get_settings(), "desk_read_profiles", False)
    item, _, _ = _stored(db)
    profiles, rows = social_posts.people_pages(db, item, dict(item.extra["post"]))
    assert profiles == [] and rows[0]["outcome"] == "unreadable" and "DESK_READ_PROFILES" in rows[0]["why"]
    assert not [c for c in calls if c["actor"] == ACTOR]


def test_profile_links_in_a_facebook_post_count_too():
    found = linkedin_profiles.in_text("Meet our new director https://www.linkedin.com/in/jane-doe-123/?originalSubdomain=us "
                                      "and https://www.linkedin.com/company/tedcomd")
    assert found == [{"name": None, "url": "https://www.linkedin.com/in/jane-doe-123"}]


def test_a_profile_is_not_taken_for_a_post():
    assert not social_posts._is_post(RawArticle(url=PUBLIC))
    assert social_posts._is_post(RawArticle(url="https://www.linkedin.com/posts/tedcomd_x-activity-1-abcd"))
