"""Scoop Radar: reading SEC Form D filings and federal awards, matching them, and writing a story from them."""

import json
from datetime import date

import pytest

from app.models import DraftJob, GeneratedArticle, Signal
from app.services import draft_jobs, radar, writer
from app.services.fetch import edgar, usaspending
from app.services.llm.router import LLMRouter

FORM_D_XML = """<?xml version="1.0"?>
<edgarSubmission>
  <submissionType>D</submissionType>
  <primaryIssuer>
    <cik>0002148440</cik><entityName>Treseder AI, Inc.</entityName>
    <issuerAddress><city>BALTIMORE</city><stateOrCountry>MD</stateOrCountry></issuerAddress>
    <jurisdictionOfInc>DELAWARE</jurisdictionOfInc><entityType>Corporation</entityType>
    <yearOfInc><withinFiveYears>true</withinFiveYears><value>2025</value></yearOfInc>
  </primaryIssuer>
  <relatedPersonsList>
    <relatedPersonInfo>
      <relatedPersonName><firstName>Alexandra</firstName><middleName>Lauren</middleName><lastName>Rudow</lastName></relatedPersonName>
      <relatedPersonRelationshipList><relationship>Executive Officer</relationship><relationship>Director</relationship></relatedPersonRelationshipList>
      <relationshipClarification></relationshipClarification>
    </relatedPersonInfo>
  </relatedPersonsList>
  <offeringData>
    <industryGroup><industryGroupType>Telecommunications</industryGroupType></industryGroup>
    <issuerSize><revenueRange>Decline to Disclose</revenueRange></issuerSize>
    <typeOfFiling><newOrAmendment><isAmendment>false</isAmendment></newOrAmendment><dateOfFirstSale><value>2026-11-23</value></dateOfFirstSale></typeOfFiling>
    <typesOfSecuritiesOffered><isOtherType>true</isOtherType><descriptionOfOtherType>SAFEs</descriptionOfOtherType></typesOfSecuritiesOffered>
    <minimumInvestmentAccepted>0</minimumInvestmentAccepted>
    <offeringSalesAmounts><totalOfferingAmount>2000000</totalOfferingAmount><totalAmountSold>1250000</totalAmountSold><totalRemaining>750000</totalRemaining></offeringSalesAmounts>
    <investors><hasNonAccreditedInvestors>false</hasNonAccreditedInvestors><totalNumberAlreadyInvested>7</totalNumberAlreadyInvested></investors>
  </offeringData>
</edgarSubmission>"""

HIT = {
    "_source": {
        "ciks": ["0002148440"], "display_names": ["Treseder AI, Inc.  (CIK 0002148440)"], "file_date": "2026-12-04",
        "biz_states": ["MD"], "biz_locations": ["Baltimore, MD"], "form": "D", "adsh": "0002148440-26-000002", "items": ["06B"],
    }
}
FUND_HIT = {
    "_source": {
        "ciks": ["0001509645"], "display_names": ["BCM Partners Fund, LP  (CIK 0001509645)"], "file_date": "2026-12-07",
        "biz_states": ["MD"], "biz_locations": ["Bethesda, MD"], "form": "D/A", "adsh": "0001509645-26-000001", "items": ["06B", "3C", "3C.7"],
    }
}
AWARD = {
    "Award ID": "693JJ326C000011", "Recipient Name": "BLINKLY, INC.", "Award Amount": 199988.88,
    "Description": "FY26 SBIR PHASE I AWARD TO BLINKLY, INC. UNDER TOPIC NO. 26-FH1: EDGE AI-V2X INTEGRATED PROTOTYPE",
    "Awarding Agency": "Department of Transportation", "Awarding Sub Agency": "Federal Highway Administration",
    "Start Date": "2026-11-23", "generated_internal_id": "CONT_AWD_693JJ326C000011_6925",
    "Recipient Location": {"city_name": "WASHINGTON", "state_code": "DC"},
}


def test_parse_search_hit_and_document():
    row = edgar.parse_hit(HIT)
    assert row["company"] == "Treseder AI, Inc." and row["city"] == "Baltimore" and row["state"] == "MD"
    assert row["cik"] == "2148440" and not row["is_fund"] and not row["is_amendment"]
    fund = edgar.parse_hit(FUND_HIT)
    assert fund["is_fund"] and fund["is_amendment"]
    doc = edgar.parse_form_d(FORM_D_XML)
    assert doc["total_sold"] == 1_250_000 and doc["total_offering"] == 2_000_000 and doc["investors"] == 7
    assert doc["securities"] == ["SAFEs"] and doc["industry"] == "Telecommunications" and doc["year_incorporated"] == 2025
    assert doc["people"] == [{"name": "Alexandra Lauren Rudow", "roles": ["Executive Officer", "Director"], "note": None}]
    assert edgar.filing_url("2148440", "0002148440-26-000002").endswith("/2148440/000214844026000002/0002148440-26-000002-index.htm")


def test_parse_award():
    a = usaspending.parse_award(AWARD)
    assert a["company"] == "Blinkly, Inc." and a["state"] == "DC" and a["phase"] == "I" and a["program"] == "SBIR"
    assert a["url"].endswith("CONT_AWD_693JJ326C000011_6925")


def test_money_and_names():
    assert radar.money(1_250_000) == "$1.2M" and radar.money(2_000_000) == "$2M" and radar.money(199_988) == "$200K"
    assert radar.name_key("Treseder AI, Inc.") == radar.name_key("TRESEDER AI INC") == "treseder ai"


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(edgar, "search_form_d", lambda http, states, start, end: [edgar.parse_hit(HIT), edgar.parse_hit(FUND_HIT)])
    monkeypatch.setattr(edgar, "fetch_form_d", lambda http, cik, adsh: edgar.parse_form_d(FORM_D_XML))
    monkeypatch.setattr(usaspending, "sbir_awards", lambda http, states, start, end: [usaspending.parse_award(AWARD)])


def test_check_adds_records_once_and_matches_earlier_coverage(db, offline):
    db.add(GeneratedArticle(headline="Treseder AI wins pitch night", slug="x", body_md="Treseder AI won.", status="published"))
    db.commit()
    out = radar.check(db, days=7, today=date(2026, 12, 8))
    assert out["added"] == 3 and out["form_d_found"] == 2 and out["awards_found"] == 1 and out["errors"] == []
    sig = db.query(Signal).filter_by(kind="form_d", is_fund=False).one()
    assert sig.title == "Treseder AI, Inc. raised $1.2M of a $2M round (SAFEs)"
    assert sig.amount == 1_250_000 and sig.city == "Baltimore"
    assert sig.matched and sig.matched[0]["kind"] == "story" and sig.matched[0]["name"] == "Treseder AI wins pitch night"
    award = db.query(Signal).filter_by(kind="award").one()
    assert award.title == "Blinkly, Inc. won a $200K SBIR Phase I award from Federal Highway Administration"
    assert radar.check(db, days=7, today=date(2026, 12, 8))["added"] == 0  # seen before: skipped
    assert radar.last_check(db)["added"] == 0


def test_fact_lines_say_raised_only_for_money_already_sold(db, offline):
    radar.check(db, days=7, today=date(2026, 12, 8))
    sig = db.query(Signal).filter_by(kind="form_d", is_fund=False).one()
    text = "\n".join(radar.fact_lines(sig))
    assert "Amount already sold, according to the filing: $1.2M ($1,250,000)." in text
    assert "Total offering amount: $2M" in text
    assert "It does not name investors." in text
    assert "The filing lists Alexandra Lauren Rudow as executive officer and director." in text


def test_api_lists_hides_funds_and_dismisses(api, offline):
    assert api.post("/api/radar/check", json={"days": 7}).json()["added"] == 3
    body = api.get("/api/radar").json()
    assert [s["kind"] for s in body["items"]] == ["form_d", "award"] or {s["kind"] for s in body["items"]} == {"form_d", "award"}
    assert all(not s["is_fund"] for s in body["items"])
    assert len(api.get("/api/radar", params={"funds": True}).json()["items"]) == 3
    sid = body["items"][0]["id"]
    assert api.patch(f"/api/radar/{sid}", json={"status": "dismissed"}).json()["status"] == "dismissed"
    assert api.get("/api/radar").json()["counts"] == {"new": 1, "drafted": 0, "dismissed": 1}
    assert api.put("/api/radar/settings", json={"states": ["XX"]}).status_code == 422
    assert api.put("/api/radar/settings", json={"states": ["md", "pa"], "awards": False}).json()["states"] == ["MD", "PA"]


class FakeWriter:
    name = "gemini"
    last_model = "fake-1"

    def __init__(self):
        self.calls = []

    def available(self):
        return True

    def complete(self, system, user, **kw):
        self.calls.append((system, user))
        if "PUBLIC RECORDS" in system:
            ids = [int(p.split(" ")[0]) for p in user.split("SOURCE ")[1:]]
            return json.dumps({
                "headline": "Baltimore startup Treseder AI raises $1.25 million", "dek": "d",
                "body_md": "Treseder AI raised money, according to a filing with the SEC.", "summary": "s", "key_points": ["k"],
                "category": "Business", "tags": ["funding"], "fact_map": [{"claim": "raised", "source_ids": ids}],
            })
        if "fact-checker" in system:
            return json.dumps({"verdict": "pass", "unsupported": []})
        return json.dumps({"queries": ["startup office"]})


def test_write_story_from_a_filing(api, offline, monkeypatch, sqlite_session_factory):
    fake = FakeWriter()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    monkeypatch.setattr(draft_jobs, "session_factory", sqlite_session_factory)
    monkeypatch.setattr(draft_jobs, "start", draft_jobs.run)
    api.post("/api/radar/check", json={"days": 7})
    sid = next(s["id"] for s in api.get("/api/radar").json()["items"] if s["kind"] == "form_d")
    job = api.post("/api/radar/stories", json={"ids": [sid]})
    assert job.status_code == 202 and job.json()["origin"] == "signals"
    with sqlite_session_factory() as db:
        j = db.get(DraftJob, job.json()["id"])
        assert j.status == "done", j.error
        sig = db.get(Signal, sid)
        assert sig.status == "drafted" and sig.article_id == j.article_id
    writer_call = next(u for s, u in fake.calls if "PUBLIC RECORDS" in s)
    assert "Amount already sold" in writer_call and "Treseder AI wins" not in writer_call
    listed = api.get("/api/radar", params={"status": "drafted"}).json()["items"]
    assert listed[0]["article_status"] == "draft"
    assert api.post("/api/radar/stories", json={"ids": [99999]}).status_code == 422


def test_sector_sorts_funds_and_property_deals_out():
    assert radar.sector({"industry": "Pooled Investment Fund"}) == "fund"
    assert radar.sector({"industry": "Other", "securities": ["equity", "pooled investment fund interests"]}) == "fund"
    assert radar.sector({"industry": "Residential"}) == "real_estate"
    assert radar.sector({"industry": "Other Technology"}) == "company"
