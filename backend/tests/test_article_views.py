"""The Checked tab: a draft somebody opened, and who opened it."""

from app.models import GeneratedArticle
from tests.test_users import client, people  # noqa: F401  (fixtures: real sign-in, one account per role)


def drafts(db, n=2):
    rows = [GeneratedArticle(headline=f"H{i}", slug=f"h{i}", body_md="Text", category="General", status="draft") for i in range(n)]
    db.add_all(rows)
    db.commit()
    return [a.id for a in rows]


def tab(client, who, checked):  # noqa: F811
    r = client.get(f"/api/articles?stream=p24&status=draft&checked={checked}", headers=who).json()
    return {a["id"] for a in r["items"]}, r["checked_count"], r["counts"]["draft"]


def test_opening_a_draft_checks_it(client, people, db):  # noqa: F811
    a, b = drafts(db)
    u, adm = people["user"], people["admin"]
    client.get(f"/api/articles/{a}", headers=u)  # reading the data alone (a refetch) isn't a visit
    assert tab(client, u, "yes") == (set(), 0, 2)
    for _ in range(2):
        r = client.post(f"/api/articles/{a}/views", headers=u).json()
    assert r["checked"] and [o["name"] for o in r["opened"]] == ["User"] and r["opened"][0]["you"]
    assert r["not_opened"] is None  # only admins see who hasn't
    assert tab(client, adm, "yes") == ({a}, 1, 2) and tab(client, adm, "no") == ({b}, 1, 2)
    v = client.get(f"/api/articles/{a}/views", headers=adm).json()
    assert [o["name"] for o in v["not_opened"]] == ["Admin"]
    card = client.get("/api/articles?checked=yes", headers=adm).json()["items"][0]
    assert card["checked"] and card["opened_by"][0]["name"] == "User"
    assert client.post("/api/articles/999/views", headers=u).status_code == 404


def test_a_master_admins_visit_stays_secret(client, people, db):  # noqa: F811
    a, _ = drafts(db)
    for who in ("owner", "master"):
        client.post(f"/api/articles/{a}/views", headers=people[who])
        assert tab(client, people[who], "yes")[0] == {a}
    for who in ("admin", "user"):
        assert tab(client, people[who], "yes") == (set(), 0, 2)
        for url in (f"/api/articles/{a}/views", "/api/articles"):
            text = client.get(url, headers=people[who]).text
            assert "Master" not in text and "Main account" not in text
    v = client.get(f"/api/articles/{a}/views", headers=people["master"]).json()
    assert {o["name"] for o in v["opened"]} == {"Master", "Main account"} and [o["name"] for o in v["not_opened"]] == ["Admin", "User"]


def test_status_changes_and_going_back(client, people, db):  # noqa: F811
    a, _ = drafts(db)
    u = people["user"]
    client.post(f"/api/articles/{a}/views", headers=u)
    r = client.post(f"/api/articles/{a}/uncheck", headers=u).json()
    assert not r["checked"] and r["opened"]  # the visit is remembered
    assert tab(client, u, "yes")[0] == set()
    client.post(f"/api/articles/{a}/views", headers=u)
    assert client.post(f"/api/articles/{a}/review", headers=u, json={"action": "reject"}).status_code == 200
    assert tab(client, u, "yes") == (set(), 0, 1)
    client.post(f"/api/articles/{a}/review", headers=u, json={"action": "reopen"})
    assert a in tab(client, u, "no")[0]
    client.delete(f"/api/users/{people['ids']['user']}", headers=people["owner"])  # a deleted account's visit keeps its name
    assert client.get(f"/api/articles/{a}/views", headers=people["admin"]).json()["opened"][0]["name"] == "User"
    assert client.delete(f"/api/articles/{a}", headers=people["admin"]).status_code < 300
