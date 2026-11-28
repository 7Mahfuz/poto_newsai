from app.models import GeneratedArticle, GeneratedArticleSource, RawArticle, Source, StoryCluster


def test_delete_source_with_articles_removes_its_articles(api, db):
    src = Source(name="Outlet", url="https://outlet.test/rss")
    other = Source(name="Other", url="https://other.test/rss")
    db.add_all([src, other])
    db.flush()
    cluster = StoryCluster(title="Story")
    db.add(cluster)
    db.flush()
    a = RawArticle(source_id=src.id, url="https://outlet.test/1", title="One", cluster_id=cluster.id)
    b = RawArticle(source_id=other.id, url="https://other.test/1", title="Two", cluster_id=cluster.id)
    db.add_all([a, b])
    db.flush()
    gen = GeneratedArticle(cluster_id=cluster.id, headline="H", slug="h", body_md="Body")
    db.add(gen)
    db.flush()
    db.add_all([
        GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=a.id),
        GeneratedArticleSource(generated_article_id=gen.id, raw_article_id=b.id),
    ])
    db.commit()
    src_id, gen_id = src.id, gen.id

    r = api.delete(f"/api/sources/{src_id}")
    assert r.status_code == 204, r.text

    db.expire_all()
    assert db.get(Source, src_id) is None
    assert db.query(RawArticle).filter_by(source_id=src_id).count() == 0
    # Drafts are kept; they only lose the link to the deleted outlet's article.
    assert db.get(GeneratedArticle, gen_id) is not None
    assert db.query(GeneratedArticleSource).filter_by(generated_article_id=gen_id).count() == 1


def test_delete_missing_source_is_404(api):
    assert api.delete("/api/sources/999").status_code == 404


def test_suggested_sources_are_valid_and_include_public_domain_feeds(api):
    from app.services.categories import CATEGORIES

    r = api.get("/api/sources/suggested")
    assert r.status_code == 200, r.text
    items = r.json()
    urls = [item["url"] for item in items]
    assert len(urls) == len(set(urls))
    for item in items:
        assert item["name"]
        assert item["type"] in {"rss", "website", "sitemap", "wordpress"}
        assert item["url"].startswith("https://")
        assert item["category"] in CATEGORIES
    for expected in (
        "https://www.dvidshub.net/rss/news",
        "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945&max=10",
        "https://www.nasa.gov/rss/dyn/lg_image_of_the_day.rss",
        "https://www.noaa.gov/rss.xml",
        "https://share.america.gov/feed/",
        "https://www.voanews.com/api/",
        "https://blogs.loc.gov/loc/feed/",
        "https://www.eff.org/rss/updates.xml",
        "https://news.mongabay.com/feed/",
        "https://globalvoices.org/feed/",
        "https://creativecommons.org/feed/",
        "https://diff.wikimedia.org/feed/",
    ):
        assert expected in urls


def test_create_wordpress_source(api):
    r = api.post(
        "/api/sources",
        json={"name": "WP Blog", "type": "wordpress", "url": "https://wp.example.com/", "category": "Technology"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["type"] == "wordpress"


def test_potomac24_list_is_valid(api):
    from app.services.categories import CATEGORIES

    r = api.get("/api/sources/potomac24")
    assert r.status_code == 200, r.text
    data = r.json()
    orgs = data["organizations"]
    assert len(orgs) == 16  # one per row of the spreadsheet
    assert len({o["id"] for o in orgs}) == len(orgs)
    feed_ids, feed_urls = set(), set()
    for o in orgs:
        assert o["name"] and o["status"] in data["status_legend"]
        assert o["links"], o["id"]
        for url in o["links"].values():
            # LinkedIn redirect wrappers and javascript: links from the sheet must be unwrapped/dropped.
            assert url.startswith("https://") and "linkedin.com/redir" not in url, url
        # Every org answers every channel, so the UI can show a full can / can't matrix.
        assert set(o["capabilities"]) == set(data["channel_legend"]), o["id"]
        assert all(c["level"] in {"yes", "partial", "no", "none"} and c["note"] for c in o["capabilities"].values())
        if o["status"] == "ready":
            assert any(f["quality"] == "ready" for f in o["feeds"]), o["id"]
        for f in o["feeds"]:
            assert f["type"] in {"rss", "website", "sitemap", "wordpress", "events"}
            assert f["category"] in CATEGORIES and f["channel"] in data["channel_legend"]
            assert f["url"].startswith("https://") and f["added"] is False
            feed_ids.add(f["id"])
            feed_urls.add(f["url"])
    assert len(feed_ids) == len(feed_urls) == sum(len(o["feeds"]) for o in orgs)
    # Spam feed must never be offered for one-click adding.
    assert next(o for o in orgs if o["id"] == "connectpreneur")["feeds"] == []


def test_potomac24_list_marks_added_feeds(api, db):
    db.add(Source(name="MTC", url="https://mdtechcouncil.com/feed"))  # trailing slash differs on purpose
    db.commit()
    orgs = {o["id"]: o for o in api.get("/api/sources/potomac24").json()["organizations"]}
    mtc = {f["channel"]: f["added"] for f in orgs["md-tech-council"]["feeds"]}
    assert mtc == {"news": True, "mentions": False}
    assert not any(f["added"] for f in orgs["mcedc"]["feeds"])


def test_create_events_source(api):
    r = api.post(
        "/api/sources",
        json={"name": "EB", "type": "events", "url": "https://www.eventbrite.com/d/md--baltimore/business--events/", "category": "Business"},
    )
    assert r.status_code == 201, r.text
