"""User accounts: master admin, admin and user, and what each may see and do."""

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.models import GeneratedArticle, User

MASTER = ("owner@potomac.example", "owner-password-1")
PW = "a-good-password"


@pytest.fixture
def client(sqlite_session_factory, monkeypatch):
    """The API with real sign-in."""
    from app.config import get_settings
    from app.db import get_db
    from app.main import app

    monkeypatch.setattr(get_settings(), "admin_email", "Owner@Potomac.example")
    monkeypatch.setattr(get_settings(), "admin_password", MASTER[1])
    from app.api import accounts

    monkeypatch.setattr(accounts, "login_throttle", auth.LoginThrottle())

    def _db():
        with sqlite_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client, email, password=PW):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def people(client):
    """Headers of a master admin, an admin and a user, plus their ids."""
    m = login(client, *MASTER)
    ids = {}
    for role in ("master", "admin", "user"):
        r = client.post("/api/users", headers=m, json={"email": f" {role.title()}@x.example", "name": role.title(), "role": role, "password": PW})
        assert r.status_code == 201, r.text
        ids[role] = r.json()["id"]
    return {"owner": m, "ids": ids, **{role: login(client, f"{role}@x.example") for role in ids}}


def emails(client, headers):
    return [u["email"] for u in client.get("/api/users", headers=headers).json()]


def test_who_sees_whom(client, people):
    everyone = ["owner@potomac.example", "master@x.example", "admin@x.example", "user@x.example"]
    assert emails(client, people["owner"]) == everyone
    assert emails(client, people["master"]) == everyone
    r = client.get("/api/users", headers=people["admin"])
    assert [u["role"] for u in r.json()] == ["admin", "user"]
    assert "master" not in r.text and "owner" not in r.text and "password" not in r.text
    assert client.get("/api/users", headers=people["user"]).status_code == 403


def test_everyone_has_the_newsroom_but_only_admins_manage_users(client, people):
    for who in ("owner", "master", "admin", "user"):
        assert client.get("/api/articles", headers=people[who]).status_code == 200
        assert client.get("/api/settings/config", headers=people[who]).status_code == 200
    new = {"email": "n@x.example", "name": "N", "role": "user", "password": PW}
    uid = people["ids"]["admin"]
    assert client.post("/api/users", headers=people["user"], json=new).status_code == 403
    assert client.patch(f"/api/users/{uid}", headers=people["user"], json={"name": "Z"}).status_code == 403
    assert client.delete(f"/api/users/{uid}", headers=people["user"]).status_code == 403
    assert client.get("/api/users").status_code == 401


def test_an_admin_cannot_reach_or_make_a_master_admin(client, people):
    a, mid = people["admin"], people["ids"]["master"]
    missing = client.patch("/api/users/9999", headers=a, json={"name": "Z"})
    for r in (client.patch(f"/api/users/{mid}", headers=a, json={"password": "taken-over-now"}),
              client.delete(f"/api/users/{mid}", headers=a)):
        assert (r.status_code, r.json()) == (404, missing.json())
    made = {"email": "n@x.example", "name": "N", "role": "master", "password": PW}
    assert client.post("/api/users", headers=a, json=made).status_code == 422
    for uid in (people["ids"]["user"], people["ids"]["admin"]):
        assert client.patch(f"/api/users/{uid}", headers=a, json={"role": "master"}).status_code in (409, 422)
    # A master admin's email: refused without saying whose it is.
    for email in ("owner@potomac.example", "MASTER@x.example"):
        r = client.post("/api/users", headers=a, json={**made, "role": "user", "email": email})
        assert r.status_code == 409 and "already" not in r.text and "master" not in r.text
    assert client.post("/api/users", headers=a, json={**made, "role": "user", "email": "user@x.example"}).status_code == 409
    assert client.post("/api/users", headers=a, json={**made, "role": "admin"}).status_code == 201


def test_changes_apply_at_once(client, people):
    o, uid = people["owner"], people["ids"]["user"]
    assert client.patch(f"/api/users/{uid}", headers=o, json={"role": "admin"}).status_code == 200
    assert client.get("/api/users", headers=people["user"]).status_code == 200  # same token, new role
    client.patch(f"/api/users/{uid}", headers=o, json={"active": False})
    assert client.get("/api/articles", headers=people["user"]).status_code == 401
    r = client.post("/api/auth/login", json={"email": "user@x.example", "password": PW})
    assert r.status_code == 403 and "switched off" in r.text
    client.patch(f"/api/users/{uid}", headers=o, json={"active": True})
    assert client.get("/api/articles", headers=people["user"]).status_code == 401  # the old session stays ended
    login(client, "user@x.example")
    aid = people["ids"]["admin"]
    assert client.delete(f"/api/users/{aid}", headers=o).status_code == 204
    assert client.get("/api/articles", headers=people["admin"]).status_code == 401


def test_nobody_locks_themselves_out(client, people):
    a, aid = people["admin"], people["ids"]["admin"]
    for change in ({"role": "user"}, {"active": False}, {"password": "another-password"}):
        assert client.patch(f"/api/users/{aid}", headers=a, json=change).status_code == 409
    assert client.delete(f"/api/users/{aid}", headers=a).status_code == 409
    assert client.patch(f"/api/users/{aid}", headers=a, json={"name": "New Name", "role": "admin"}).status_code == 200


def test_passwords(client, people, sqlite_session_factory):
    u = people["user"]
    change = {"current_password": "wrong", "new_password": "my-new-password"}
    assert client.post("/api/auth/password", headers=u, json=change).status_code == 400
    r = client.post("/api/auth/password", headers=u, json={**change, "current_password": PW})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=u).status_code == 401  # other devices
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()["role"] == "user"
    assert client.post("/api/auth/login", json={"email": "user@x.example", "password": PW}).status_code == 401
    assert client.post("/api/auth/password", headers=people["owner"], json={**change, "current_password": MASTER[1]}).status_code == 409
    # Reset by an admin; short ones refused.
    uid = people["ids"]["user"]
    assert client.patch(f"/api/users/{uid}", headers=people["admin"], json={"password": "short"}).status_code == 422
    assert client.patch(f"/api/users/{uid}", headers=people["admin"], json={"password": "reset-by-admin"}).status_code == 200
    login(client, "USER@x.example ", "reset-by-admin")
    with sqlite_session_factory() as db:
        row = db.get(User, uid)
        assert "reset-by-admin" not in row.password_hash and row.last_login_at is not None


def test_tokens_from_before_user_accounts(client):
    """The owner stays signed in after the update; a token for any other address is worth nothing."""
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {auth.create_token('owner@potomac.example')}"}).json() == {
        "id": 0, "email": "owner@potomac.example", "name": "Main account", "role": "master", "built_in": True}
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {auth.create_token('x@x.example')}"}).status_code == 401


def test_a_draft_does_not_give_the_master_admin_away(client, people, db):
    a = GeneratedArticle(
        headline="H", slug="h", body_md="Text", category="General", status="draft",
        image_candidates=[{"url": "https://x.example/1.jpg", "rights_confirmed": True, "rights_confirmed_by": e}
                          for e in ("owner@potomac.example", "master@x.example", "user@x.example")],
        fact_check={"overrides": [{"action": "approve", "risks": [], "by": "Owner@potomac.example", "at": ""}]})
    db.add(a)
    db.commit()
    for who in ("admin", "user"):
        r = client.get(f"/api/articles/{a.id}", headers=people[who])
        assert r.status_code == 200
        assert "owner@" not in r.text.lower() and "master@" not in r.text and "user@x.example" in r.text
    r = client.get(f"/api/articles/{a.id}", headers=people["owner"])
    assert "owner@" in r.text and "master@" in r.text


# ---- Emails through Resend ----------------------------------------------------------------------------


@pytest.fixture
def outbox(monkeypatch, sqlite_session_factory):
    """Resend set up, with a fake server that keeps the emails."""
    import httpx

    from app.api import accounts
    from app.config import get_settings
    from app.services import mail

    sent = []
    s = get_settings()
    monkeypatch.setattr(s, "resend_api_key", "re_test")
    monkeypatch.setattr(s, "email_from", "NewsAI <newsai@x.example>")
    monkeypatch.setattr(s, "app_url", "https://app.example/")
    monkeypatch.setattr(accounts, "SessionLocal", sqlite_session_factory)

    def post(url, headers, json, timeout):
        assert url == "https://api.resend.com/emails" and headers["Authorization"] == "Bearer re_test"
        if json["to"] == ["bad@x.example"]:
            return httpx.Response(403, json={"message": "The x.example domain is not verified."})
        sent.append(json)
        return httpx.Response(200, json={"id": "1"})

    monkeypatch.setattr(mail.httpx, "post", post)
    return sent


def link_token(email):
    link = next(w for w in email["text"].split() if w.startswith("https://"))
    assert link.startswith("https://app.example/set-password#")
    return link.split("#")[1]


def test_invite_by_email(client, people, outbox):
    new = {"email": "n@x.example", "name": "<b>N</b>", "role": "user"}
    r = client.post("/api/users", headers=people["admin"], json=new)
    assert r.status_code == 201 and r.json()["email_error"] is None
    assert outbox[0]["to"] == ["n@x.example"] and "<b>N" not in outbox[0]["html"]
    assert "admin" not in outbox[0]["text"].lower()
    token = link_token(outbox[0])
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401  # not a session
    body = {"token": token, "new_password": "chosen-by-myself"}
    assert client.post("/api/auth/set-password", json={**body, "new_password": "short"}).status_code == 422
    r = client.post("/api/auth/set-password", json=body)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()["email"] == "n@x.example"
    login(client, "n@x.example", "chosen-by-myself")
    assert client.post("/api/auth/set-password", json=body).status_code == 400  # works once


def test_a_failed_invite_keeps_the_account_and_says_why(client, people, outbox):
    r = client.post("/api/users", headers=people["admin"], json={"email": "bad@x.example", "name": "B", "role": "user"})
    assert r.status_code == 201 and "not verified" in r.json()["email_error"]
    r = client.post(f"/api/users/{r.json()['id']}/email-link", headers=people["admin"])
    assert r.status_code == 502 and "not verified" in r.text


def test_forgot_password(client, people, outbox):
    answers = [client.post("/api/auth/forgot", json={"email": e}) for e in ("User@x.example", "nobody@x.example", "owner@potomac.example")]
    assert {(r.status_code, r.text) for r in answers} == {(202, '{"ok":true}')}
    assert [m["to"] for m in outbox] == [["user@x.example"]]
    token = link_token(outbox[0])
    client.patch(f"/api/users/{people['ids']['user']}", headers=people["owner"], json={"active": False})
    assert client.post("/api/auth/set-password", json={"token": token, "new_password": "a-new-password"}).status_code == 400
    assert client.post("/api/auth/set-password", json={"token": people["admin"]["Authorization"][7:], "new_password": "a-new-password"}).status_code == 400
    codes = [client.post("/api/auth/forgot", json={"email": "user@x.example"}).status_code for _ in range(4)]
    assert codes[-1] == 429
    login(client, "admin@x.example")  # asking for links doesn't block signing in


def test_email_link_from_the_list(client, people, outbox):
    a, ids = people["admin"], people["ids"]
    assert client.post(f"/api/users/{ids['user']}/email-link", headers=a).status_code == 204
    assert outbox[0]["subject"] == "Set a new NewsAI password"
    assert client.post(f"/api/users/{ids['master']}/email-link", headers=a).status_code == 404
    assert client.post(f"/api/users/{ids['user']}/email-link", headers=people["user"]).status_code == 403


def test_without_resend(client, people):
    assert client.get("/api/auth/options").json() == {"email": False}
    assert client.post("/api/auth/forgot", json={"email": "user@x.example"}).status_code == 409
    assert client.post("/api/users", headers=people["admin"], json={"email": "n@x.example", "name": "N", "role": "user"}).status_code == 409
