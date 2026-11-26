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
