import base64
import io
from datetime import date

import httpx
import pytest

from app.services import potomac24_list as p24
from app.services import potomac24_scan
from app.services.fetch import youtube
from app.services.fetch.rss import FeedItem
from app.services.sources import FetchResult


def _orgs(api):
    r = api.get("/api/sources/potomac24")
    assert r.status_code == 200, r.text
    return r.json()


def test_list_starts_from_bundled_file(api):
    data = _orgs(api)
    assert data["edited"] is False
    assert len(data["organizations"]) >= 16
    assert all("health" in f for o in data["organizations"] for f in o["feeds"])


def test_add_edit_remove_organization(api):
    r = api.post("/api/sources/potomac24/orgs", json={
        "name": "Baltimore Startup Hub", "org_type": "Incubator",
        "links": {"website": "https://hub.example.org/", "linkedin": "https://www.linkedin.com/company/hub"},
    })
    assert r.status_code == 201, r.text
    org = r.json()
    assert org["id"] == "baltimore-startup-hub"
    assert org["status"] == "partial"
    assert [f["channel"] for f in org["feeds"]] == ["news", "mentions"]

    assert api.post("/api/sources/potomac24/orgs", json={"name": "baltimore startup hub"}).status_code == 409

    r = api.patch(f"/api/sources/potomac24/orgs/{org['id']}", json={
        "note": "Weekly newsletter", "links": {"website": "https://new.example.org/"},
    })
    assert r.status_code == 200, r.text
    assert r.json()["note"] == "Weekly newsletter"
    assert r.json()["feeds"][0]["url"] == "https://new.example.org/"  # auto feed follows the website

    data = _orgs(api)
    assert data["edited"] is True
    assert any(o["id"] == org["id"] for o in data["organizations"])

    assert api.delete(f"/api/sources/potomac24/orgs/{org['id']}").status_code == 204
    assert all(o["id"] != org["id"] for o in _orgs(api)["organizations"])
    assert api.delete(f"/api/sources/potomac24/orgs/{org['id']}").status_code == 404


def test_reset_returns_to_bundled_list(api):
    api.post("/api/sources/potomac24/orgs", json={"name": "Temp Org"})
    assert api.post("/api/sources/potomac24/reset").status_code == 204
    data = _orgs(api)
    assert data["edited"] is False
    assert all(o["name"] != "Temp Org" for o in data["organizations"])


def _sheet() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Potomac24.com"])
    ws.append(["Sl. No", "Name", "Types", "Website", "Linkdin", "Facebook", "Youtube", "Event Page"])
    ws.append([1, "TEDCO", "Venture", "Link", "Link", None, None, None])
    ws["D3"].hyperlink = "https://www.tedcomd.com/"
    ws["E3"].hyperlink = "https://www.linkedin.com/company/tedco-new"
    ws.append([2, "Frederick Innovative Technology Center", "Incubator", "https://fitci.org/", "Link", None, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_spreadsheet_merges_by_name(api):
    payload = {"filename": "list.xlsx", "data_base64": base64.b64encode(_sheet()).decode()}
    r = api.post("/api/sources/potomac24/import", json=payload)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rows"] == 2
    assert out["added"] == ["Frederick Innovative Technology Center"]
    assert out["updated"] == ["TEDCO"]  # LinkedIn link changed

    orgs = {o["name"]: o for o in _orgs(api)["organizations"]}
    assert orgs["TEDCO"]["links"]["linkedin"] == "https://www.linkedin.com/company/tedco-new"
    assert orgs["Frederick Innovative Technology Center"]["links"] == {"website": "https://fitci.org/"}


def test_import_rejects_non_spreadsheets(api):
    bad = {"filename": "list.xlsx", "data_base64": base64.b64encode(b"not a zip").decode()}
    r = api.post("/api/sources/potomac24/import", json=bad)
    assert r.status_code == 400 and "Excel" in r.json()["detail"]
    assert api.post("/api/sources/potomac24/import", json={"filename": "a.csv", "data_base64": ""}).status_code == 400


def test_scan_records_feed_health(api, db, monkeypatch):
    def fake(*, type, url, limit, selectors=None, **_):
        if "bing.com" in url:
            raise ValueError("timeout")
        return FetchResult([FeedItem(url=f"{url}#1", title="One")], "rss")

    monkeypatch.setattr(potomac24_scan, "fetch_source", fake)
    assert api.post("/api/sources/potomac24/scan", json={"org_ids": ["md-tech-council"]}).status_code == 200
    org = next(o for o in _orgs(api)["organizations"] if o["id"] == "md-tech-council")
    health = {f["channel"]: f["health"] for f in org["feeds"]}
    assert health["news"]["ok"] is True and health["news"]["count"] == 1
    assert health["mentions"]["ok"] is False and health["mentions"]["fail_streak"] == 1


def test_recheck_status_rules():
    data = {"organizations": [
        {"id": "a", "name": "A", "status": "partial", "feeds": [{"url": "https://a/f", "quality": "ready"}]},
        {"id": "b", "name": "B", "status": "ready", "feeds": [{"url": "https://b/f", "quality": "ready"}]},
        {"id": "c", "name": "C", "status": "ready", "feeds": [{"url": "https://c/f", "quality": "ready"}]},
        {"id": "d", "name": "D", "status": "manual", "feeds": [{"url": "https://d/f", "quality": "partial"}]},
    ]}
    state = {
        "https://a/f": {"ok": True, "fail_streak": 0},
        "https://b/f": {"ok": False, "fail_streak": 1},  # one failure: keep "ready"
        "https://c/f": {"ok": False, "fail_streak": 2},  # failing twice in a row: blocked
        "https://d/f": {"ok": False, "fail_streak": 5},  # manual is never touched
    }
    changes = p24.apply_recheck(data, state, today=date(2026, 12, 1))
    assert {c["org_id"]: c["to"] for c in changes} == {"a": "ready", "c": "blocked"}
    assert data["checked_on"] == "2026-12-01"
    assert [o["status"] for o in data["organizations"]] == ["ready", "ready", "blocked", "manual"]


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/user/MDTEDCO", {"forUsername": "MDTEDCO"}),
    ("https://www.youtube.com/channel/UC123", {"id": "UC123"}),
    ("https://www.youtube.com/@visitbaltimore", {"forHandle": "@visitbaltimore"}),
    ("https://www.youtube.com/c/UMBCtube", {"forHandle": "@UMBCtube"}),
])
def test_youtube_channel_query(url, expected):
    assert youtube.channel_query(url) == expected


def test_youtube_latest_reads_uploads(monkeypatch):
    monkeypatch.setattr(youtube, "get_settings", lambda: type("S", (), {"youtube_api_key": "k"})())
    youtube._uploads_cache.clear()

    def handler(req: httpx.Request):
        if req.url.path.endswith("/channels"):
            assert req.url.params["forUsername"] == "MDTEDCO"
            return httpx.Response(200, json={"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        assert req.url.params["playlistId"] == "UU1"
        return httpx.Response(200, json={"items": [
            {"snippet": {"title": "Demo day", "description": "Pitches", "publishedAt": "2026-11-20T15:00:00Z",
                         "resourceId": {"videoId": "abc"}, "thumbnails": {"high": {"url": "https://i.ytimg.com/abc.jpg"}}}},
            {"snippet": {"title": "Private video", "resourceId": {"videoId": "zzz"}}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        items = youtube.latest("https://www.youtube.com/user/MDTEDCO", http, 5)
    assert [i.url for i in items] == ["https://www.youtube.com/watch?v=abc"]
    assert items[0].image_url == "https://i.ytimg.com/abc.jpg"
    assert items[0].published_at.year == 2026


def test_youtube_feeds_appear_only_with_a_key(api, monkeypatch):
    assert not any(f["type"] == "youtube" for o in _orgs(api)["organizations"] for f in o["feeds"])
    monkeypatch.setattr(youtube, "enabled", lambda: True)
    data = _orgs(api)
    tedco = next(o for o in data["organizations"] if o["id"] == "tedco")
    assert any(f["type"] == "youtube" for f in tedco["feeds"])
    assert tedco["capabilities"]["youtube"]["level"] == "yes"
