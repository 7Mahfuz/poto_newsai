"""scripts/clear_news.py: empties the newsroom, keeps what isn't news, and the backup really goes back."""

import pytest

from app.models import DeskItem, DraftJob, GeneratedArticle, RawArticle, Signal, Source, StoryCluster
from scripts import clear_news

from tests.test_daily_desk import NOW


@pytest.fixture
def news(db):
    src = Source(name="TEDCO", url="https://tedco.test")
    cluster = StoryCluster(title="Old cluster")
    db.add_all([src, cluster])
    db.flush()

    def story(n, stream="p24", status="draft", shared=None):
        raw = RawArticle(source_id=src.id, url=f"https://tedco.test/{n}", title=n, published_at=NOW, embedding=[0.5] * 768)
        a = GeneratedArticle(headline=n, slug=n, body_md="b", category="Business", status=status, stream=stream, tags=["x"],
                             sources=[raw, *([shared] if shared else [])])
        db.add(a)
        db.flush()
        d = DeskItem(url=raw.url, title=n, title_key=n, org_id="tedco", org_name="TEDCO", section="news", stream=stream,
                     status="drafted", published_at=NOW, found_at=NOW, article_id=a.id)
        db.add(d)
        db.flush()
        db.add(DraftJob(title=n, status="done", request={"desk_item_id": d.id}, article_id=a.id))
        return a, d, raw

    pub, pub_item, pub_raw = story("published", status="published")
    draft, _, _ = story("draft", shared=pub_raw)  # also uses the published story's page
    story("general", stream="general")
    for n, stream, extra in (("old", "p24", None), ("merged", "p24", {"merged_into": pub_item.id})):
        db.add(DeskItem(url=f"https://x.test/{n}", title=n, title_key=n, org_name="X", section="news", stream=stream,
                        status="older", found_at=NOW, extra=extra))
    db.add(DraftJob(title="failed", status="failed", request={"items": []}))
    db.add(Signal(kind="form_d", source_ref="1", company="A", title="A raised", url="https://sec.test", article_id=draft.id))
    db.commit()
    return db


def _names(db, model, col="title"):
    return sorted(getattr(x, col) for x in db.query(model))


def test_clears_the_news_and_keeps_published_stories_with_their_sources(news):
    clear_news.clear(news, clear_news.plan(news))
    news.commit()
    assert _names(news, GeneratedArticle, "headline") == ["published"]
    assert _names(news, DeskItem) == ["merged", "published"]  # so it isn't found and written again
    assert _names(news, RawArticle) == ["published"]
    assert _names(news, DraftJob) == ["published"]
    assert news.query(StoryCluster).count() == 0
    assert news.query(Signal).one().article_id is None and news.query(Source).count() >= 1


def test_one_stream_or_everything(news):
    only = clear_news.plan(news, ("p24",))
    assert len(only["generated_articles"]) == 1 and only["story_clusters"] == set()
    clear_news.clear(news, only)
    news.commit()
    assert _names(news, GeneratedArticle, "headline") == ["general", "published"]
    clear_news.clear(news, clear_news.plan(news, published=True))
    news.commit()
    assert [news.query(m).count() for m in (GeneratedArticle, DeskItem, RawArticle, DraftJob)] == [0, 0, 0, 0]


def test_the_backup_goes_back(news, tmp_path):
    def look():
        news.expire_all()
        return (
            sorted((a.id, a.headline, a.stream, tuple(a.tags or []), a.created_at, tuple(sorted(s.url for s in a.sources))) for a in news.query(GeneratedArticle)),
            sorted((d.id, d.url, d.article_id, d.status, d.published_at) for d in news.query(DeskItem)),
            sorted((r.id, r.url, len(r.embedding)) for r in news.query(RawArticle)),
            sorted((j.id, j.title, j.article_id, str(j.request)) for j in news.query(DraftJob)),
            news.query(Signal).one().article_id,
        )

    before = look()
    ids = clear_news.plan(news)
    counts = clear_news.backup(news, ids, tmp_path / "b.json.gz")
    assert counts["generated_articles"] == 2
    clear_news.clear(news, ids)
    news.commit()
    assert look() != before
    clear_news.restore(news, tmp_path / "b.json.gz")
    news.commit()
    assert look() == before
    with pytest.raises(FileExistsError):  # never over an older backup
        clear_news.backup(news, ids, tmp_path / "b.json.gz")


def test_restore_keeps_news_found_again(news, tmp_path):
    ids = clear_news.plan(news)
    clear_news.backup(news, ids, tmp_path / "b.json.gz")
    clear_news.clear(news, ids)
    news.add(RawArticle(id=900, source_id=news.query(Source).filter_by(name="TEDCO").one().id, url="https://tedco.test/draft", title="found again"))
    news.add(DeskItem(url="https://tedco.test/draft", title="found again", title_key="k", org_name="X", section="news", status="older", found_at=NOW))
    news.commit()
    clear_news.restore(news, tmp_path / "b.json.gz")
    news.commit()
    draft = news.query(GeneratedArticle).filter_by(headline="draft").one()
    assert sorted(s.title for s in draft.sources) == ["found again", "published"]
    assert news.query(DeskItem).filter_by(url="https://tedco.test/draft").one().title == "found again"


def test_waits_while_stories_are_being_written(news):
    assert clear_news.busy(news) is None
    news.add(DraftJob(title="now", status="running", request={}))
    news.commit()
    assert "being written" in clear_news.busy(news)
