"""Review queue "Get social posts": today's LinkedIn and Facebook posts through Apify (faked here), merged with
what the desk already has, then written."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.models import DeskItem, DraftJob, RawArticle
from app.services import daily_desk, draft_jobs, social_posts

NOW = datetime.now(timezone.utc)
TODAY_START = daily_desk.day_bounds(daily_desk.eastern_day(NOW))[0]
LONG = (
    "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems\n\n"
    "Space Phoenix Systems is developing space logistics infrastructure to support the transportation, management, "
    "and return of payloads from orbit. The company will use the funding to grow its Maryland team."
)


def li_post(n, text, when, slug="tedcomd"):
    return {
        "type": "post", "id": str(n), "linkedinUrl": f"https://www.linkedin.com/posts/{slug}_x-activity-{n}-abcd",
        "content": text, "postedAt": {"date": when.isoformat().replace("+00:00", "Z")},
        "author": {"name": "TEDCO", "publicIdentifier": slug, "linkedinUrl": f"https://www.linkedin.com/company/{slug}/"},
        "postImages": [{"url": "https://media.licdn.com/img.jpg"}],
    }


@pytest.fixture
def apify(monkeypatch):
    """Fake Apify: returns whatever each actor was given in `answers`, records what was asked."""
    calls: list[dict] = []
    answers: dict[str, list] = {}
    # Token behaviour: "ok" (default), "refused" (expired/revoked), "broke" (no credit left this month).
    behaviour: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        kind = behaviour.get(token, "ok")
        if kind == "refused":
            return httpx.Response(401, json={"error": {"type": "token-not-valid", "message": "Authentication token is not valid"}})
        if path.endswith("/users/me"):
            return httpx.Response(200, json={"data": {"username": f"user-{token}"}})
        if path.endswith("/users/me/limits"):
            used = 5.0 if kind == "broke" else 0.42
            return httpx.Response(200, json={"data": {"current": {"monthlyUsageUsd": used}, "limits": {"maxMonthlyUsageUsd": 5},
                                                      "monthlyUsageCycle": {"endAt": "2027-01-01T00:00:00Z"}}})
        if request.method == "POST" and path.endswith("/runs"):
            if kind == "broke":
                return httpx.Response(402, json={"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "Not enough usage"}})
            actor = path.split("/acts/")[1].split("/")[0]
            calls.append({"actor": actor, "token": token, "params": dict(request.url.params), "body": json.loads(request.content)})
            return httpx.Response(201, json={"data": {"id": f"run-{actor}", "status": "SUCCEEDED", "defaultDatasetId": actor}})
        if path.startswith("/v2/datasets/"):
            return httpx.Response(200, json=answers.get(path.split("/")[3], []))
        return httpx.Response(404, json={"error": {"message": "not found"}})

    s = get_settings()
    monkeypatch.setattr(s, "apify_token", "test-token")
    monkeypatch.setattr(social_posts, "_apify", lambda token=None: httpx.Client(
        transport=httpx.MockTransport(handler), headers={"Authorization": f"Bearer {token or social_posts.tokens()[0]}"}))
    monkeypatch.setattr(draft_jobs, "run", lambda job_id: None)
    return calls, answers, behaviour


def test_post_time_comes_from_the_number_in_its_link():
    # TEDCO's Dec 3 post: LinkedIn's own page says 2026-12-03T15:04:42.773Z.
    t = social_posts.activity_time("https://www.linkedin.com/posts/tedcomd_tedco-maryland-activity-7534271404280578048-dNMD")
    # (the activity is recorded a millisecond after the post itself)
    assert abs(t - datetime(2026, 12, 3, 15, 4, 42, 773000, tzinfo=timezone.utc)) < timedelta(seconds=1)


def test_linkedin_post_is_read_with_its_organization_and_links(db):
    plist = social_posts.pages(db)["linkedin"]
    item = li_post(7534271404280578048, LONG + "\nRead more: https://lnkd.in/eBGdFHq8 and https://www.citybiz.co/article/1/ #TEDCO",
                   NOW)
    post = social_posts.from_linkedin(item, plist)
    assert post["org_id"] == "tedco" and post["org_name"] == "TEDCO"
    assert post["links"] == ["https://www.citybiz.co/article/1/"]  # readable links only
    assert post["short_links"] == ["https://lnkd.in/eBGdFHq8"]  # LinkedIn's robots.txt: never followed
    assert post["image_url"] == "https://media.licdn.com/img.jpg"


def test_facebook_post_uses_the_real_link_and_its_page(db):
    plist = social_posts.pages(db)["facebook"]
    post = social_posts.from_facebook({
        "url": "https://www.facebook.com/MDTEDCO/posts/pfbid1", "text": LONG, "time": NOW.isoformat(),
        "inputUrl": "https://www.facebook.com/MDTEDCO", "pageName": "TEDCO",
        "link": "https://www.tedcomd.com/news/space-phoenix",
        "textReferences": [{"url": "https://l.facebook.com/l.php?u=x", "external_url": "https://www.prnewswire.com/a.html"}],
        "media": [{"photo_image": {"uri": "https://scontent.fbcdn.net/p.jpg"}}],
    }, plist)
    assert post["org_id"] == "tedco"
    assert post["links"] == ["https://www.tedcomd.com/news/space-phoenix", "https://www.prnewswire.com/a.html"]
    assert post["image_url"] == "https://scontent.fbcdn.net/p.jpg"


def test_run_reads_only_today_merges_the_same_story_and_starts_drafts(db, apify):
    calls, answers, _ = apify
    # The website scan / news mentions already found this story today.
    known = DeskItem(url="https://www.citybiz.co/space-phoenix", title="TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                     title_key="k", org_id="tedco", org_name="TEDCO", channel="mentions", section="funding", status="older",
                     attempts=0, published_at=NOW, found_at=NOW)
    db.add(known)
    db.commit()
    other = "Join TEDCO this Friday for an informational webinar on the Pava LaPere Innovation Acceleration Grant Program. " * 3
    answers["harvestapi~linkedin-company-posts"] = [
        li_post(7534271404280578048, LONG, NOW),  # same story as `known`
        li_post(7533180435569442817, other, NOW),  # new
        li_post(7531356655754727424, "Last week's report " * 20, TODAY_START - timedelta(days=2)),  # not today
        li_post(7531356655754727425, "Great day!", NOW),  # short, no link
    ]
    answers["apify~facebook-posts-scraper"] = []

    social_posts.begin(db)
    state = social_posts.run(db, "http://api.test")

    assert state["status"] == "done", state
    li, fb = calls
    assert li["actor"] == "harvestapi~linkedin-company-posts"
    assert "https://www.linkedin.com/company/tedcomd" in li["body"]["targetUrls"]
    assert not any("/groups/" in u for u in li["body"]["targetUrls"])  # group posts aren't public
    assert li["body"]["postedLimitDate"].startswith(daily_desk.eastern_day(NOW).isoformat())  # today only
    assert fb["body"]["onlyPostsNewerThan"] == TODAY_START.strftime("%Y-%m-%dT%H:%M:%S")
    assert float(li["params"]["maxTotalChargeUsd"]) == get_settings().apify_max_charge_usd

    s = state["stats"]
    assert (s["posts"], s["new"], s["merged"], s["short"]) == (3, 2, 1, 1)
    assert s["writing"] == 2  # the merged story and the webinar post
    assert state["usage"]["used_usd"] == 0.42 and state["usage"]["working"] == 1

    db.expire_all()
    known = db.get(DeskItem, known.id)
    assert known.status == "writing" and known.extra["social_posts"][0]["url"].endswith("7534271404280578048-abcd")
    short = db.query(DeskItem).filter(DeskItem.title == "Great day!").one()
    assert short.status == "older"
    assert db.query(DraftJob).count() == 2

    # A second press finds the same posts again: nothing new, nothing written twice.
    social_posts.begin(db)
    again = social_posts.run(db, "http://api.test")
    assert (again["stats"]["seen"], again["stats"]["new"], again["stats"]["writing"]) == (3, 0, 0)


def test_run_reads_the_chosen_past_days_only(db, apify):
    calls, answers, _ = apify
    today = daily_desk.eastern_day(NOW)
    first, last = today - timedelta(days=2), today - timedelta(days=1)
    start, end = daily_desk.day_bounds(first)[0], daily_desk.day_bounds(last)[1]
    other = "Join TEDCO this Friday for an informational webinar on the Pava LaPere Innovation Acceleration Grant Program. " * 3
    answers["harvestapi~linkedin-company-posts"] = [
        li_post(7533180435569442817, other, start + timedelta(hours=3)),  # in the range
        li_post(7534271404280578048, LONG, NOW),  # today: after the range
        li_post(7531356655754727424, "Older report " * 20, start - timedelta(days=1)),  # before the range
    ]
    answers["apify~facebook-posts-scraper"] = []

    state = social_posts.begin(db, date_from=first, date_to=last)
    assert (state["date_from"], state["date_to"]) == (first.isoformat(), last.isoformat())
    state = social_posts.run(db, "http://api.test")

    assert state["status"] == "done", state
    li, fb = calls
    assert li["body"]["postedLimitDate"].startswith(first.isoformat())
    assert li["body"]["maxPosts"] == get_settings().apify_max_posts_per_page * 3  # room for the posts since then
    assert fb["body"]["onlyPostsNewerThan"] == start.strftime("%Y-%m-%dT%H:%M:%S")
    assert fb["body"]["onlyPostsOlderThan"] == end.strftime("%Y-%m-%dT%H:%M:%S")
    assert (state["stats"]["posts"], state["stats"]["new"]) == (1, 1)


def test_begin_refuses_future_and_long_ranges(db, apify):
    today = daily_desk.eastern_day(NOW)
    with pytest.raises(social_posts.SocialError, match="haven't happened"):
        social_posts.begin(db, date_from=today + timedelta(days=1), date_to=today + timedelta(days=2))
    with pytest.raises(social_posts.SocialError, match="at most"):
        social_posts.begin(db, date_from=today - timedelta(days=10), date_to=today)


def test_linkedin_only_never_calls_facebook(db, apify):
    # Facebook's actor charges for every page, even one with no posts today: it's opt-in on the page.
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]
    social_posts.begin(db, ["linkedin"])
    state = social_posts.run(db)
    assert [c["actor"] for c in calls] == ["harvestapi~linkedin-company-posts"]
    assert state["status"] == "done" and list(state["pages"]) == ["linkedin"] and state["stats"]["new"] == 1
    with pytest.raises(social_posts.SocialError, match="Pick"):
        social_posts.begin(db, [])


def test_one_platform_failing_keeps_the_other(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]
    real = social_posts.run_actor

    def flaky(http, actor, payload, max_items):
        if "facebook" in actor:
            raise social_posts.SocialError("Apify answered HTTP 500.")
        return real(http, actor, payload, max_items)

    monkeypatch.setattr(social_posts, "run_actor", flaky)
    social_posts.begin(db)
    state = social_posts.run(db)
    assert state["status"] == "done" and state["stats"]["new"] == 1
    assert state["errors"] == ["Facebook: Apify answered HTTP 500."]


def test_post_item_is_written_from_its_linked_article_and_the_post(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG + "\nhttps://www.citybiz.co/a/", NOW)]
    social_posts.begin(db)
    social_posts.run(db)
    item = db.query(DeskItem).filter(DeskItem.channel == "linkedin").one()

    def fake_picks(db_, picks):
        src = social_posts._source_for(db_, picks[0])
        raw = RawArticle(source_id=src.id, url=picks[0].url, title="City Biz story", text="Full article. " * 50, status="picked")
        db_.add(raw)
        db_.flush()
        return [raw], []

    used = {}
    monkeypatch.setattr(social_posts, "store_picks", fake_picks)
    monkeypatch.setattr(daily_desk, "generate_from_sources",
                        lambda db_, sources, style_note=None: used.update(sources=sources, note=style_note))
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    daily_desk.write_item(db, item, cats=[])
    urls = [s.url for s in used["sources"]]
    assert urls == ["https://www.citybiz.co/a/", item.url]
    post = used["sources"][1]
    assert post.text.startswith("TEDCO posted on LinkedIn on ") and "Space Phoenix" in post.text
    # The post's own photo goes with it: the draft shows the real picture, not only an AI drawing.
    assert post.image_url == "https://media.licdn.com/img.jpg"
    assert used["note"] is None  # a real article to write from: a normal story


def test_post_only_draft_is_a_brief_without_invented_detail(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]  # no link
    social_posts.begin(db)
    social_posts.run(db)
    item = db.query(DeskItem).filter(DeskItem.channel == "linkedin").one()
    used = {}
    monkeypatch.setattr(daily_desk, "generate_from_sources",
                        lambda db_, sources, style_note=None: used.update(sources=sources, note=style_note))
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    daily_desk.write_item(db, item, cats=[])
    assert [s.url for s in used["sources"]] == [item.url]
    assert used["note"] == social_posts.POST_ONLY_NOTE


def test_post_photo_reaches_the_draft_for_items_saved_before_the_note_kept_it(db, apify, monkeypatch):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]
    social_posts.begin(db)
    social_posts.run(db)
    item = db.query(DeskItem).filter(DeskItem.channel == "linkedin").one()
    assert item.extra["post"]["image_url"] == "https://media.licdn.com/img.jpg"
    note = {k: v for k, v in item.extra["post"].items() if k != "image_url"}  # as stored by the old code
    item.extra = {"post": note}
    db.commit()
    used = {}
    monkeypatch.setattr(daily_desk, "generate_from_sources",
                        lambda db_, sources, style_note=None: used.update(sources=sources))
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    daily_desk.write_item(db, item, cats=[])
    assert used["sources"][0].image_url == "https://media.licdn.com/img.jpg"


def test_short_post_without_a_readable_link_is_not_written(db, apify):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, "Proud of our team! https://lnkd.in/abc", NOW)]
    social_posts.begin(db)
    social_posts.run(db)
    item = db.query(DeskItem).filter(DeskItem.channel == "linkedin").one()
    assert item.status == "older"
    with pytest.raises(daily_desk.DeskSkip, match="too short"):
        daily_desk.write_item(db, item, cats=[])


def test_api_explains_when_apify_isnt_set_up(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "apify_token", "")
    status = api.get("/api/desk/social").json()
    assert status["configured"] is False and status["pages"]["linkedin"] >= 10 and status["last"] is None
    r = api.post("/api/desk/social")
    assert r.status_code == 422 and "APIFY_TOKEN" in r.json()["detail"]


def test_api_starts_one_run_at_a_time(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "apify_token", "t")
    monkeypatch.setattr("app.api.desk.threading.Thread", lambda **kw: type("T", (), {"start": lambda self: None})())
    first = api.post("/api/desk/social")
    assert first.status_code == 202 and first.json()["status"] == "running"
    second = api.post("/api/desk/social")
    assert second.status_code == 409 and "already" in second.json()["detail"]


def test_drafts_and_desk_items_say_which_posts_they_came_from(api, db):
    from app.models import GeneratedArticle, Source

    src = Source(name="TEDCO on LinkedIn", type="manual", url="internal://picked/tedco-on-linkedin", active=False, category="Business")
    db.add(src)
    db.flush()
    post = RawArticle(source_id=src.id, url="https://www.linkedin.com/posts/tedcomd_x-activity-7533180435569442817-abcd",
                      title="Post", text="t", status="picked")
    page = RawArticle(source_id=src.id, url="https://www.citybiz.co/a/", title="Article", text="t", status="picked")
    art = GeneratedArticle(headline="Space Phoenix", slug="space-phoenix", body_md="b", category="Business", status="draft",
                           sources=[page, post])
    db.add(art)
    db.add(DeskItem(url="https://www.citybiz.co/a/", title="Space Phoenix", title_key="k", org_name="TEDCO", channel="mentions",
                    section="funding", status="drafted", attempts=0, published_at=NOW, found_at=NOW,
                    extra={"social_posts": [{"platform": "facebook", "url": "https://www.facebook.com/MDTEDCO/posts/pfbid1"}]}))
    db.commit()

    card = api.get("/api/articles").json()["items"][0]
    assert card["social_posts"] == [{"platform": "linkedin", "url": post.url}]  # the article link isn't a post
    assert card["website_url"] == "https://www.citybiz.co/a/"  # badges: Website and LinkedIn

    day = api.get("/api/desk").json()
    item = next(i for i in day["items"] if i["url"] == "https://www.citybiz.co/a/")
    assert item["social_posts"] == [{"platform": "facebook", "url": "https://www.facebook.com/MDTEDCO/posts/pfbid1"}]
    assert item["website_url"] == "https://www.citybiz.co/a/"  # badges: Website and Facebook


def test_several_tokens_skip_expired_and_used_up_ones(db, apify, monkeypatch):
    calls, answers, behaviour = apify
    monkeypatch.setattr(get_settings(), "apify_token", "old, broke, good")
    behaviour.update(old="refused", broke="broke")
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]
    social_posts.begin(db, ["linkedin"])
    state = social_posts.run(db)
    assert state["status"] == "done" and state["stats"]["new"] == 1
    assert [c["token"] for c in calls] == ["good"]  # the expired and the used-up tokens were never used
    u = state["usage"]
    assert (u["total"], u["working"], u["refused"], u["used_up"]) == (3, 1, 1, 1)


def test_token_running_out_mid_run_hands_over_to_the_next(db, apify, monkeypatch):
    calls, answers, behaviour = apify
    monkeypatch.setattr(get_settings(), "apify_token", "a,b")
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, LONG, NOW)]
    statuses = social_posts.tokens_status()  # both looked fine when the run started...
    behaviour["a"] = "broke"  # ...then "a" ran out
    posts, _, errors = social_posts.fetch_today(db, TODAY_START, ["linkedin"], social_posts.usable_order(statuses))
    assert len(posts) == 1 and errors == [] and [c["token"] for c in calls] == ["b"]


def test_no_usable_token_says_why(db, apify, monkeypatch):
    calls, answers, behaviour = apify
    monkeypatch.setattr(get_settings(), "apify_token", "x,y")
    behaviour.update(x="refused", y="broke")
    social_posts.begin(db)
    state = social_posts.run(db)
    assert state["status"] == "failed" and calls == []
    assert state["error"] == ("All 2 Apify tokens are unusable (1 expired or revoked, 1 out of credit this month). "
                              "See Settings > Apify tokens.")


def test_settings_shows_each_token_without_revealing_it(api, apify, monkeypatch):
    calls, answers, behaviour = apify
    monkeypatch.setattr(get_settings(), "apify_token", "secret-good,secret-old")
    behaviour["secret-old"] = "refused"
    body = api.get("/api/settings/apify").json()
    assert [(t["key"], t["state"]) for t in body["tokens"]] == [("token #1", "working"), ("token #2", "refused")]
    assert "secret" not in json.dumps([{k: v for k, v in t.items() if k != "username"} for t in body["tokens"]])
    assert (body["summary"]["working"], body["summary"]["refused"], body["summary"]["left_usd"]) == (1, 1, 4.58)
    assert api.get("/api/settings/config").json()["key_counts"]["apify"] == 2


# ---- Cross-check: website news found after the post ------------------------------------------------------------
def _post_item(db, apify, text, extra_links=""):
    calls, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = [li_post(7533180435569442817, text + extra_links, NOW)]
    social_posts.begin(db, ["linkedin"])
    social_posts.run(db)
    return db.query(DeskItem).filter(DeskItem.channel == "linkedin").one()


def _scan(url, title, org_id="tedco"):
    return {"items": [{"url": url, "title": title, "summary": None, "org_id": org_id, "org_name": "TEDCO",
                       "channel": "news", "published_at": NOW}]}


def test_website_news_found_after_the_post_joins_the_post_as_one_story(db, apify, api):
    item = _post_item(db, apify, LONG)
    assert api.get("/api/desk").json()["items"][0]["website_url"] is None  # LinkedIn only, so far

    stats = daily_desk.collect(db, _scan("https://www.tedcomd.com/news/space-phoenix",
                                         "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems"), NOW)
    assert stats["joined_posts"] == 1 and stats["queued"] == 0  # not a second story
    db.expire_all()
    web = db.query(DeskItem).filter(DeskItem.url == "https://www.tedcomd.com/news/space-phoenix").one()
    assert web.status == "duplicate" and web.extra["merged_into"] == item.id and "LinkedIn post" in web.error
    item = db.get(DeskItem, item.id)
    assert item.extra["websites"][0]["url"] == web.url

    shown = next(i for i in api.get("/api/desk").json()["items"] if i["id"] == item.id)
    assert shown["website_url"] == web.url and shown["social_posts"][0]["platform"] == "linkedin"  # both badges


def test_post_item_is_written_from_the_website_news_that_joined_it(db, apify, monkeypatch):
    item = _post_item(db, apify, LONG, "\nhttps://www.citybiz.co/a/")
    daily_desk.collect(db, _scan("https://www.tedcomd.com/news/space-phoenix",
                                 "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems"), NOW)
    tried = []

    def fake_picks(db_, picks):
        tried.append(picks[0].url)
        src = social_posts._source_for(db_, picks[0])
        raw = RawArticle(source_id=src.id, url=picks[0].url, title="TEDCO news", text="Full article. " * 50, status="picked")
        db_.add(raw)
        db_.flush()
        return [raw], []

    used = {}
    monkeypatch.setattr(social_posts, "store_picks", fake_picks)
    monkeypatch.setattr(daily_desk, "generate_from_sources", lambda db_, sources, style_note=None: used.update(sources=sources))
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    db.expire_all()
    daily_desk.write_item(db, db.get(DeskItem, item.id), cats=[])
    assert tried == ["https://www.tedcomd.com/news/space-phoenix"]  # the organization's own page first
    assert [s.url for s in used["sources"]] == ["https://www.tedcomd.com/news/space-phoenix", item.url]


def test_short_post_waiting_for_an_article_is_queued_when_the_website_story_arrives(db, apify):
    short = "TEDCO invests $500,000 in Space Phoenix Systems"  # too short to write from on its own
    item = _post_item(db, apify, short)
    assert item.status == "older"
    daily_desk.collect(db, _scan("https://www.tedcomd.com/news/sp", "TEDCO Invests $500,000 in Space Phoenix Systems"), NOW)
    db.expire_all()
    item = db.get(DeskItem, item.id)
    assert item.status == "queued" and item.error is None


def test_different_website_news_stays_its_own_story(db, apify):
    _post_item(db, apify, LONG)
    stats = daily_desk.collect(db, _scan("https://www.tedcomd.com/news/grants", "TEDCO opens applications for rural business grants"), NOW)
    assert stats["joined_posts"] == 0 and stats["queued"] == 1
    # Another organization's headline never joins TEDCO's post, even with the same words.
    stats = daily_desk.collect(db, _scan("https://other.test/sp", "Venture Funds Invest $500,000 in Space Phoenix Systems", "mdtech"), NOW)
    assert stats["joined_posts"] == 0
