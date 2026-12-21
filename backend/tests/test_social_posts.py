"""Review queue "Get social posts": today's LinkedIn and Facebook posts through Apify (faked here), merged with
what the desk already has, then written."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.models import DeskItem, DraftJob, RawArticle
from app.services.picked import Pick
from app.services import daily_desk, draft_jobs, social_posts

NOW = datetime.now(timezone.utc)
TODAY_START = daily_desk.day_bounds(daily_desk.eastern_day(NOW))[0]
LONG = (
    "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems\n\n"
    "Space Phoenix Systems is developing space logistics infrastructure to support the transportation, management, "
    "and return of payloads from orbit. The company will use the funding to grow its Maryland team."
)


class Draft:
    """Stands in for the written draft (generate_from_sources is faked)."""
    fact_check: dict | None = None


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

    def fake_picks(db_, picks, via_apify=False):
        out = []
        for pick in picks:
            src = social_posts._source_for(db_, pick)
            out.append(RawArticle(source_id=src.id, url=pick.url, title="City Biz story", text="Full article. " * 50, status="picked"))
            db_.add(out[-1])
        db_.flush()
        return out, []

    used = {}
    monkeypatch.setattr(social_posts, "store_picks", fake_picks)
    monkeypatch.setattr(daily_desk, "generate_from_sources",
                        lambda db_, sources, style_note=None: used.update(sources=sources, note=style_note) or Draft())
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    daily_desk.write_item(db, item, cats=[])
    urls = [s.url for s in used["sources"]]
    assert urls == ["https://www.citybiz.co/a/", item.url]
    post = used["sources"][1]
    # No platform name in the source text: it would reach the facts and then the story.
    assert post.text.startswith("TEDCO announced on ") and "Space Phoenix" in post.text and "LinkedIn" not in post.text
    # The post's own photo goes with it: the draft shows the real picture, not only an AI drawing.
    assert post.image_url == "https://media.licdn.com/img.jpg"
    # A real article and the post: one full story from both, never naming LinkedIn or the website.
    assert used["note"] == f"{social_posts.COMBINE_NOTE} {social_posts.NO_PLATFORM_NOTE}"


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
    assert used["note"] == f"{social_posts.POST_ONLY_NOTE} {social_posts.NO_PLATFORM_NOTE}"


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

    def fake_picks(db_, picks, via_apify=False):
        out = []
        for pick in picks:
            tried.append(pick.url)
            src = social_posts._source_for(db_, pick)
            out.append(RawArticle(source_id=src.id, url=pick.url, title="TEDCO news", text=LONG + " Full article." * 50, status="picked"))
            db_.add(out[-1])
        db_.flush()
        return out, []

    used = {}
    monkeypatch.setattr(social_posts, "store_picks", fake_picks)
    monkeypatch.setattr(daily_desk, "generate_from_sources", lambda db_, sources, style_note=None: used.update(sources=sources) or Draft())
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    db.expire_all()
    daily_desk.write_item(db, db.get(DeskItem, item.id), cats=[])
    # The organization's own page first, then the post's own link: every page telling the story is combined.
    assert tried == ["https://www.tedcomd.com/news/space-phoenix", "https://www.citybiz.co/a/"]
    assert [s.url for s in used["sources"]] == ["https://www.tedcomd.com/news/space-phoenix", "https://www.citybiz.co/a/", item.url]


def test_short_post_waiting_for_an_article_is_queued_when_the_website_story_arrives(db, apify):
    short = "TEDCO invests $500,000 in Space Phoenix Systems"  # too short to write from on its own
    item = _post_item(db, apify, short)
    assert item.status == "older"
    daily_desk.collect(db, _scan("https://www.tedcomd.com/news/sp", "TEDCO Invests $500,000 in Space Phoenix Systems"), NOW)
    db.expire_all()
    item = db.get(DeskItem, item.id)
    assert item.status == "queued" and item.error is None


def test_different_website_news_stays_its_own_story(db, apify):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    _post_item(db, apify, LONG)
    stats = daily_desk.collect(db, _scan("https://www.tedcomd.com/news/grants", "TEDCO opens applications for rural business grants"), NOW)
    assert stats["joined_posts"] == 0 and stats["queued"] == 1
    # Another organization's headline never joins TEDCO's post, even with the same words.
    stats = daily_desk.collect(db, _scan("https://other.test/sp", "Venture Funds Invest $500,000 in Space Phoenix Systems", "mdtech"), NOW)
    assert stats["joined_posts"] == 0


GIFT_GUIDE = (
    "MADE BY JOHNS HOPKINS: A HOLIDAY GIFT GUIDE\n\n"
    "This holiday season, shop with founders whose businesses were built with support from the Johns Hopkins "
    "University Pava Marie LaPere Center for Entrepreneurship.\n\n"
    "Every purchase supports an entrepreneur in the Johns Hopkins community and helps keep Baltimore's startup scene growing."
)
PAVA = "Pava Marie LaPere Center for Entrepreneurship"


def test_post_naming_its_own_organization_is_not_merged_into_another_story(db, apify):
    """Draft 126: the Pava Center's Dec gift-guide post was merged into a July WBAL article because both name
    "Johns Hopkins ... Pava Marie LaPere Center". The organization's name is not a match."""
    _, answers, _ = apify
    old = DeskItem(url="https://www.wbaltv.com/article/pava", title="Student, alumni interest in entrepreneurship surges at "
                   "Johns Hopkins' Pava Marie LaPere Center", title_key="k", org_id="pava-center", org_name=PAVA, channel="news",
                   section="news", status="older", attempts=0, published_at=NOW, found_at=NOW)
    db.add(old)
    db.commit()
    post = li_post(7536806289369182210, GIFT_GUIDE, NOW, slug="pava-center")
    post["author"]["name"] = PAVA
    answers["harvestapi~linkedin-company-posts"] = [post]
    answers["apify~facebook-posts-scraper"] = []
    social_posts.begin(db)
    state = social_posts.run(db, "http://api.test")
    assert (state["stats"]["new"], state["stats"]["merged"]) == (1, 0), state["stats"]
    db.expire_all()
    assert not (db.get(DeskItem, old.id).extra or {}).get("social_posts")


def test_same_headline_months_apart_is_not_the_same_story(db, apify):
    _, answers, _ = apify
    old = DeskItem(url="https://www.citybiz.co/space-phoenix", title="TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                   title_key="k", org_id="tedco", org_name="TEDCO", channel="news", section="funding", status="older",
                   attempts=0, published_at=NOW - timedelta(days=160), found_at=NOW)
    db.add(old)
    db.commit()
    answers["harvestapi~linkedin-company-posts"] = [li_post(7534271404280578048, LONG, NOW)]
    answers["apify~facebook-posts-scraper"] = []
    social_posts.begin(db)
    state = social_posts.run(db, "http://api.test")
    assert (state["stats"]["new"], state["stats"]["merged"]) == (1, 0), state["stats"]
    assert social_posts.same_story("TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems", LONG, "TEDCO")
    assert social_posts.close_in_time(NOW, NOW - timedelta(days=2))
    assert not social_posts.close_in_time(NOW, NOW - timedelta(days=160))
    assert social_posts.close_in_time(None, NOW)  # undated: the headline decides


# ---- Double checks before a post and a page become one draft ------------------------------------------------------
WBAL = (
    "Student, alumni interest in entrepreneurship surges at Johns Hopkins' Pava Marie LaPere Center\n"
    "Student interest in entrepreneurship at Johns Hopkins University has surged. The Pava Marie LaPere Center for "
    "Entrepreneurship has become a focal point for students and alumni exploring business opportunities. According to "
    "a survey conducted by the school, it has seen a 37% increase during the 2025-26 school year. The accelerator "
    "program received 50 applicants six years ago and more than 1,000 this fiscal year. The center also offers a "
    "Social Innovation Lab for community members with social enterprises."
)


def _fake_pages(monkeypatch, pages: dict[str, tuple[str, datetime | None]], tried: list | None = None):
    """store_picks reads `pages` ({url: (text, published_at)}) instead of the web."""
    def fake(db_, picks, via_apify=False):
        out = []
        for pick in picks:
            if tried is not None:
                tried.append(pick.url)
            if pick.url not in pages:
                continue
            text, when = pages[pick.url]
            src = social_posts._source_for(db_, pick)
            out.append(RawArticle(source_id=src.id, url=pick.url, title=pick.title or "Page", text=text,
                                  published_at=when, status="picked"))
            db_.add(out[-1])
        db_.flush()
        return out, []
    monkeypatch.setattr(social_posts, "store_picks", fake)


def _write(db, monkeypatch, item):
    used = {}

    class Gen:
        fact_check = {"verdict": "pass"}

    def gen(db_, sources, style_note=None):
        used.update(sources=sources, note=style_note)
        used["gen"] = Gen()
        return used["gen"]

    monkeypatch.setattr(daily_desk, "generate_from_sources", gen)
    monkeypatch.setattr(daily_desk, "file_article", lambda *a, **k: None)
    daily_desk.write_item(db, item, cats=[])
    return used


def test_bogus_auto_links_and_home_pages_are_not_article_links():
    readable, short = social_posts._links(
        "Named at the 2026 Technical.ly Awards. Mo.Na. Gems. Apply: http://bit.ly/alum2027 https://lnkd.in/eevMgfEx",
        ["http://Technical.ly", "http://Mo.Na", "https://pavacenter.jhu.edu/", "https://www.citybiz.co/a/"])
    assert readable == ["https://www.citybiz.co/a/", "http://bit.ly/alum2027"]
    assert short == ["https://lnkd.in/eevMgfEx"]


def test_joined_website_page_about_another_story_is_left_out(db, apify, monkeypatch):
    item = _post_item(db, apify, GIFT_GUIDE + " " + "Shop Brevitē backpacks and Mo.Na. Gems jewelry. " * 3)
    item.extra = {**item.extra, "websites": [{"url": "https://www.wbaltv.com/article/pava", "title": "x"}]}
    db.commit()
    _fake_pages(monkeypatch, {"https://www.wbaltv.com/article/pava": (WBAL, NOW)})
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]  # the post alone: a brief
    assert used["note"] == f"{social_posts.POST_ONLY_NOTE} {social_posts.NO_PLATFORM_NOTE}"
    left = used["gen"].fact_check["source_check"]["left_out"]
    assert left[0]["url"] == "https://www.wbaltv.com/article/pava" and "opening words" in left[0]["why"]


def test_joined_page_published_months_before_the_post_is_left_out(db, apify, monkeypatch):
    item = _post_item(db, apify, LONG)
    item.extra = {**item.extra, "websites": [{"url": "https://www.tedcomd.com/news/sp", "title": "x"}]}
    db.commit()
    _fake_pages(monkeypatch, {"https://www.tedcomd.com/news/sp": (LONG, NOW - timedelta(days=150))})
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]
    assert "not within 3 days" in used["gen"].fact_check["source_check"]["left_out"][0]["why"]


def test_ai_check_can_refuse_even_a_page_the_post_links_to(db, apify, monkeypatch):
    item = _post_item(db, apify, LONG, "\nhttps://www.citybiz.co/a/")
    _fake_pages(monkeypatch, {"https://www.citybiz.co/a/": (WBAL, NOW)})
    monkeypatch.setattr(social_posts, "ai_linked_role", lambda *a: ("other", "The page is about student entrepreneurship."))
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]
    sc = used["gen"].fact_check["source_check"]
    assert sc["left_out"][0]["why"].startswith("AI check: The page is about")
    assert sc["post_links"][0]["outcome"] == "other_story"


def test_post_without_a_readable_link_is_found_on_the_web(db, apify, monkeypatch):
    from app.services import sources as sources_mod
    from app.services.fetch.rss import FeedItem

    awards = ("We're proud to share that the Johns Hopkins Alumni Accelerator has been named PROGRAMMING OF THE YEAR "
              "at the 2026 Technical.ly Awards. Our 12-week accelerator helps alumni founders grow their startups. "
              "https://lnkd.in/eevMgfEx")
    item = _post_item(db, apify, awards)
    assert item.extra["post"]["links"] == []  # only a LinkedIn short link
    asked = []

    def fake_search(*, type, url, limit, **k):
        asked.append(url)
        return sources_mod.FetchResult(items=[
            FeedItem(url="https://hub.jhu.edu/2025/12/19/holiday-drive/", title="Johns Hopkins Alumni Accelerator 2026 Technical.ly Awards",
                     published_at=NOW - timedelta(days=360)),  # right words, a year off
            FeedItem(url="https://www.linkedin.com/posts/x", title="Johns Hopkins Alumni Accelerator Technical.ly Awards", published_at=NOW),
            FeedItem(url="https://example.com/cooking", title="Ten soups for winter", published_at=NOW),
            FeedItem(url="https://www.bizjournals.com/technically-awards", title="Meet the winners of the 2026 Technical.ly Awards",
                     published_at=NOW - timedelta(days=2)),
        ], method="rss")

    monkeypatch.setattr(sources_mod, "fetch_source", fake_search)
    monkeypatch.setattr(get_settings(), "desk_web_search", True)
    tried = []
    page = "The 2026 Technical.ly Awards named the Johns Hopkins Alumni Accelerator programming of the year. " * 4
    _fake_pages(monkeypatch, {"https://www.bizjournals.com/technically-awards": (page, NOW - timedelta(days=2))}, tried)
    used = _write(db, monkeypatch, item)
    assert "Johns+Hopkins+Alumni+Accelerator" in asked[0]
    assert tried == ["https://www.bizjournals.com/technically-awards"]  # the year-old, social and unrelated results are skipped
    assert [s.url for s in used["sources"]] == ["https://www.bizjournals.com/technically-awards", item.url]
    assert used["gen"].fact_check["source_check"]["found_on_web"]["url"] == "https://www.bizjournals.com/technically-awards"


def test_every_web_page_telling_the_posts_story_is_combined_into_one_draft(db, apify, monkeypatch):
    from app.services import websearch

    item = _post_item(db, apify, LONG)  # TEDCO's Space Phoenix post, no link of its own
    monkeypatch.setattr(get_settings(), "desk_web_search", True)
    title = "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems"
    monkeypatch.setattr(websearch, "search", lambda q, limit=None, providers=None: {"query": q, "used": ["apify_google"], "errors": {}, "hits": [
        websearch.Hit(url="https://www.citybiz.co/space-phoenix", title=title, published_at=NOW),
        websearch.Hit(url="https://technical.ly/space-phoenix", title=title, published_at=NOW),  # blocks the app
        websearch.Hit(url="https://phoenixenergy.com/invest/", title="Invest in Phoenix Energy", published_at=NOW),  # blocks it too, another story
        websearch.Hit(url="https://www.linkedin.com/posts/tedco-x", title=title, published_at=NOW),  # the post itself: social
        websearch.Hit(url="https://www.tedcomd.com/news/space-phoenix", title=title, published_at=NOW - timedelta(days=1)),
    ]})
    _fake_pages(monkeypatch, {"https://www.citybiz.co/space-phoenix": (LONG + " More detail.", NOW),
                              "https://www.tedcomd.com/news/space-phoenix": (LONG + " Quote from the CEO.", NOW)})
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == ["https://www.citybiz.co/space-phoenix", "https://www.tedcomd.com/news/space-phoenix", item.url]
    assert used["note"] == f"{social_posts.COMBINE_NOTE} {social_posts.NO_PLATFORM_NOTE}"
    # What was searched and what became of each result is kept for the Review page.
    search = used["gen"].fact_check["source_check"]["search"]
    assert search["providers"] == ["apify_google"] and "Space Phoenix" in search["query"]
    outcome = {r["url"]: r["outcome"] for r in search["results"]}
    assert outcome == {"https://www.citybiz.co/space-phoenix": "used", "https://technical.ly/space-phoenix": "blocked",
                       "https://phoenixenergy.com/invest/": outcome["https://phoenixenergy.com/invest/"],
                       "https://www.tedcomd.com/news/space-phoenix": "used", "https://www.linkedin.com/posts/tedco-x": "skipped"}
    assert outcome["https://phoenixenergy.com/invest/"] in ("skipped", "blocked")
    assert "fits" not in search  # only plain data is saved
    on_web = used["gen"].fact_check["source_check"]["on_web"]
    # The same story on a site that blocks the app was tried through Apify (which couldn't read it here either).
    assert [(w["url"], w["readable"]) for w in on_web] == [
        ("https://www.citybiz.co/space-phoenix", True), ("https://www.tedcomd.com/news/space-phoenix", True),
        ("https://technical.ly/space-phoenix", False)]


def test_search_puts_the_organization_in_front_of_a_vague_first_line():
    assert social_posts.search_query("Exciting news from our venture team today!", "TEDCO") == "TEDCO Exciting news from our venture team today"
    assert social_posts.search_query("TEDCO invests in Space Phoenix Systems", "TEDCO") == "TEDCO invests in Space Phoenix Systems"


def test_post_merged_into_website_news_is_left_out_when_the_page_is_another_story(db, monkeypatch):
    note = {"platform": "linkedin", "url": "https://www.linkedin.com/posts/pava-center_gift", "author": PAVA,
            "text": GIFT_GUIDE, "published_at": NOW.isoformat(), "links": [], "short_links": []}
    item = DeskItem(url="https://www.wbaltv.com/article/pava", title="Student, alumni interest in entrepreneurship surges",
                    title_key="k", org_id="pava-center", org_name=PAVA, channel="mentions", section="news", status="queued",
                    attempts=0, published_at=NOW, found_at=NOW, extra={"social_posts": [note]})
    db.add(item)
    db.commit()
    _fake_pages(monkeypatch, {item.url: (WBAL, NOW)})
    monkeypatch.setattr(daily_desk, "store_picks", social_posts.store_picks)
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]
    assert used["sources"][0].source.name == "wbaltv.com"  # the outlet that published it, not the organization
    assert used["gen"].fact_check["source_check"]["left_out"][0]["url"] == note["url"]


def test_story_found_on_a_site_that_blocks_the_app_is_still_linked_for_the_editor(db, apify, monkeypatch):
    from app.services import sources as sources_mod
    from app.services.fetch.rss import FeedItem

    item = _post_item(db, apify, "A former Lululemon and Under Armour engineer is reinventing lacrosse tape. " * 4)
    monkeypatch.setattr(sources_mod, "fetch_source", lambda **k: sources_mod.FetchResult(items=[
        FeedItem(url="https://technical.ly/taffytape", title="A former Lululemon and Under Armour engineer is reinventing lacrosse tape",
                 published_at=NOW)], method="rss"))
    monkeypatch.setattr(get_settings(), "desk_web_search", True)
    _fake_pages(monkeypatch, {})  # technical.ly answers 403
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]
    assert used["gen"].fact_check["source_check"]["found_on_web"] == {
        "url": "https://technical.ly/taffytape", "title": "A former Lululemon and Under Armour engineer is reinventing lacrosse tape",
        "readable": False}


# ---- A match is merged, even into a story already written; a refused source becomes its own story ----------------
def _written_story(db, url, title, text, org_id="tedco", org_name="TEDCO", when=NOW):
    """A website story the desk has already drafted, with its stored page."""
    from app.models import GeneratedArticle

    page = RawArticle(source_id=social_posts._source_for(db, Pick(url=url, title=title, outlet="tedcomd.com")).id,
                      url=url, title=title, text=text, published_at=when, status="picked")
    gen = GeneratedArticle(headline=title, slug="s", body_md="Body", status="draft")
    gen.sources.append(page)
    db.add_all([page, gen])
    db.flush()
    item = DeskItem(url=url, title=title, title_key="k", org_id=org_id, org_name=org_name, channel="news", section="funding",
                    status="drafted", attempts=0, published_at=when, found_at=NOW, article_id=gen.id)
    db.add(item)
    db.commit()
    return item, gen


def _run_posts(db, apify, *posts):
    _, answers, _ = apify
    answers["harvestapi~linkedin-company-posts"] = list(posts)
    answers["apify~facebook-posts-scraper"] = []
    social_posts.begin(db)
    return social_posts.run(db, "http://api.test")


def test_post_matching_a_story_already_written_is_merged_into_its_draft(db, apify):
    item, gen = _written_story(db, "https://www.tedcomd.com/news/sp", "TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                               LONG + " More detail from TEDCO." * 5)
    state = _run_posts(db, apify, li_post(7534271404280578048, LONG, NOW))
    assert (state["stats"]["merged"], state["stats"]["new"], state["stats"]["writing"]) == (1, 0, 0)  # not written twice
    db.expire_all()
    gen = db.get(type(gen), gen.id)
    post_url = li_post(7534271404280578048, LONG, NOW)["linkedinUrl"]
    assert post_url in [s.url for s in gen.sources]  # Rewrite draft now uses the post too
    assert gen.fact_check["source_check"]["added_later"] == [
        {"url": post_url, "title": "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems", "kind": "linkedin"}]


def test_post_failing_the_check_against_a_written_story_stays_its_own_story(db, apify, monkeypatch):
    item, gen = _written_story(db, "https://www.tedcomd.com/news/sp", "TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                               LONG)
    monkeypatch.setattr(social_posts, "ai_same_story", lambda *a: (False, "Different round."))
    state = _run_posts(db, apify, li_post(7534271404280578048, LONG, NOW))
    assert (state["stats"]["merged"], state["stats"]["new"]) == (0, 1)
    db.expire_all()
    assert not db.get(type(gen), gen.id).fact_check


def test_post_from_an_author_not_on_the_list_is_only_merged_by_link(db, apify):
    known = DeskItem(url="https://www.citybiz.co/space-phoenix", title="TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                     title_key="k", org_id="tedco", org_name="TEDCO", channel="mentions", section="funding", status="older",
                     attempts=0, published_at=NOW, found_at=NOW)
    db.add(known)
    db.commit()
    stranger = li_post(7534271404280578048, LONG, NOW, slug="someone-else")
    stranger["author"]["name"] = "Someone Else"
    linked = li_post(7534271404280578049, "Read about it: https://www.citybiz.co/space-phoenix " * 5, NOW, slug="someone-else")
    linked["author"]["name"] = "Someone Else"
    state = _run_posts(db, apify, stranger, linked)
    assert (state["stats"]["merged"], state["stats"]["new"]) == (1, 1)  # the link merges; the same headline alone doesn't
    db.expire_all()
    assert [n["url"] for n in db.get(DeskItem, known.id).extra["social_posts"]] == [linked["linkedinUrl"]]


def test_merged_post_refused_when_written_becomes_its_own_story(db, apify, monkeypatch):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    item = DeskItem(url="https://www.tedcomd.com/news/sp", title="TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems",
                    title_key="k", org_id="tedco", org_name="TEDCO", channel="news", section="funding", status="older",
                    attempts=0, published_at=NOW, found_at=NOW)
    db.add(item)
    db.commit()
    post = li_post(7534271404280578048, LONG, NOW)
    _run_posts(db, apify, post)  # merged by headline: the page isn't stored yet, so it's checked when written
    db.expire_all()
    item = db.get(DeskItem, item.id)
    _fake_pages(monkeypatch, {item.url: (WBAL, NOW)})  # the page turns out to be another story
    monkeypatch.setattr(daily_desk, "store_picks", social_posts.store_picks)
    used = _write(db, monkeypatch, item)
    assert [s.url for s in used["sources"]] == [item.url]
    left = used["gen"].fact_check["source_check"]["left_out"][0]
    assert left["url"] == post["linkedinUrl"] and left["own_story"] is True
    db.expire_all()
    own = db.query(DeskItem).filter(DeskItem.url == post["linkedinUrl"]).one()
    assert own.status == "queued" and own.extra["post"]["text"] == LONG and "kept as its own story" in own.error
    assert not db.get(DeskItem, item.id).extra.get("social_posts")


def test_joined_website_page_refused_when_written_becomes_its_own_story(db, apify, monkeypatch):
    daily_desk.set_auto_news(db, True)  # the hourly behaviour: fresh items are queued for the next run
    item = _post_item(db, apify, LONG)
    daily_desk.collect(db, _scan("https://www.tedcomd.com/news/sp", "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems"), NOW)
    db.expire_all()
    item = db.get(DeskItem, item.id)
    _fake_pages(monkeypatch, {"https://www.tedcomd.com/news/sp": (WBAL, NOW)})
    used = _write(db, monkeypatch, item)
    assert used["gen"].fact_check["source_check"]["left_out"][0]["own_story"] is True
    db.expire_all()
    web = db.query(DeskItem).filter(DeskItem.url == "https://www.tedcomd.com/news/sp").one()
    assert web.status == "queued" and "merged_into" not in web.extra
    assert not db.get(DeskItem, item.id).extra.get("websites")


def test_website_news_for_a_post_already_written_joins_its_draft_after_the_check(db, apify, monkeypatch):
    from app.models import GeneratedArticle

    item = _post_item(db, apify, LONG)
    gen = GeneratedArticle(headline="H", slug="h", body_md="b", status="draft")
    db.add(gen)
    db.flush()
    item.article_id, item.status = gen.id, "drafted"
    db.commit()
    _fake_pages(monkeypatch, {"https://www.tedcomd.com/news/sp": (LONG + " Full article." * 20, NOW),
                              "https://www.tedcomd.com/news/other": (WBAL, NOW)})
    stats = daily_desk.collect(db, {"items": [
        {"url": "https://www.tedcomd.com/news/sp", "title": "TEDCO's Venture Funds Invest $500,000 in Space Phoenix Systems",
         "summary": None, "org_id": "tedco", "org_name": "TEDCO", "channel": "news", "published_at": NOW},
        {"url": "https://www.tedcomd.com/news/other", "title": "TEDCO Venture Funds Invest $500,000 in Space Phoenix Systems again",
         "summary": None, "org_id": "tedco", "org_name": "TEDCO", "channel": "news", "published_at": NOW},
    ]}, NOW)
    assert stats["joined_posts"] == 1
    db.expire_all()
    gen = db.get(GeneratedArticle, gen.id)
    assert [s.url for s in gen.sources] == ["https://www.tedcomd.com/news/sp"]
    assert gen.fact_check["source_check"]["added_later"][0]["kind"] == "website"
    other = db.query(DeskItem).filter(DeskItem.url == "https://www.tedcomd.com/news/other").one()
    assert other.status != "duplicate"  # failed the check: its own story
