"""SEC EDGAR: recent Form D filings (a company reporting that it raised money privately) by state.

Two public, free endpoints:
- EDGAR full-text search (efts.sec.gov) lists Form D filings by date and by the state of the company's
  main office, with the company name, city and the exemptions it claims (3C = a pooled investment fund).
- Each filing's primary_doc.xml has the amounts (offered, sold), the industry, the type of securities, the
  date of first sale and the executives, directors and promoters.

SEC's fair-access rules: at most 10 requests a second and an honest User-Agent (BOT_CONTACT is added when set).
"""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from datetime import date

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data"
PAGE = 100
MAX_PAGES = 5
DOC_DELAY = 0.25  # seconds between document requests: well under SEC's 10 a second


class EdgarError(Exception):
    pass


def user_agent() -> str:
    s = get_settings()
    return f"{s.http_user_agent} {s.bot_contact}".strip() if s.bot_contact else s.http_user_agent


def client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": user_agent(), "Accept": "application/json, application/xml;q=0.9, */*;q=0.5"},
        timeout=httpx.Timeout(20.0, connect=8.0),
        follow_redirects=True,
    )


def _clean_name(display: str) -> str:
    """"Treseder AI, Inc.  (CIK 0002148440)" -> "Treseder AI, Inc." """
    return display.split("(CIK", 1)[0].strip()


def parse_hit(hit: dict) -> dict | None:
    src = hit.get("_source") or {}
    adsh = src.get("adsh")
    ciks = src.get("ciks") or []
    if not adsh or not ciks:
        return None
    names = src.get("display_names") or []
    locations = src.get("biz_locations") or []
    city, _, state = (locations[0] if locations else "").rpartition(", ")
    items = [str(i) for i in src.get("items") or []]
    return {
        "adsh": adsh,
        "cik": ciks[0].lstrip("0") or "0",
        "company": _clean_name(names[0]) if names else "Unknown company",
        "co_issuers": [_clean_name(n) for n in names[1:]],
        "city": city.strip().title() or None,
        "state": (state or (src.get("biz_states") or [None])[0] or "").strip() or None,
        "filed_on": src.get("file_date"),
        "form": src.get("form") or src.get("file_type") or "D",
        "items": items,
        "is_fund": any(i.upper().startswith("3C") for i in items),
        "is_amendment": (src.get("form") or "").upper() == "D/A",
    }


def search_form_d(http: httpx.Client, states: list[str], start: date, end: date) -> list[dict]:
    """Form D and D/A filings from companies with their main office in `states`, filed between start and end."""
    out: list[dict] = []
    seen: set[str] = set()
    for page in range(MAX_PAGES):
        params = {
            "forms": "D",
            "dateRange": "custom",
            "startdt": start.isoformat(),
            "enddt": end.isoformat(),
            "locationCodes": ",".join(states),
            "from": page * PAGE,
        }
        try:
            r = http.get(SEARCH_URL, params=params)
        except httpx.HTTPError as e:
            raise EdgarError(f"SEC search could not be reached ({type(e).__name__}).") from e
        if r.status_code in (403, 429):
            raise EdgarError("SEC refused the request for now (too many requests). Try again in a few minutes.")
        if r.status_code >= 400:
            raise EdgarError(f"SEC search answered with HTTP {r.status_code}.")
        data = r.json()
        hits = (data.get("hits") or {}).get("hits") or []
        for h in hits:
            row = parse_hit(h)
            if row and row["adsh"] not in seen:
                seen.add(row["adsh"])
                out.append(row)
        total = ((data.get("hits") or {}).get("total") or {}).get("value") or 0
        if len(hits) < PAGE or (page + 1) * PAGE >= total:
            break
    return out


def filing_url(cik: str, adsh: str) -> str:
    """The filing's index page on sec.gov (readable by people)."""
    return f"{ARCHIVE}/{cik}/{adsh.replace('-', '')}/{adsh}-index.htm"


def _t(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    found = el.find(path)
    text = (found.text or "").strip() if found is not None and found.text else ""
    return text or None


def _money(v: str | None) -> float | None:
    if not v:
        return None
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None  # "Indefinite"


def parse_form_d(xml_text: str) -> dict:
    root = ET.fromstring(xml_text)
    issuer = root.find("primaryIssuer")
    offering = root.find("offeringData")
    people = []
    for p in root.findall("relatedPersonsList/relatedPersonInfo"):
        name = " ".join(x for x in (_t(p, "relatedPersonName/firstName"), _t(p, "relatedPersonName/middleName"), _t(p, "relatedPersonName/lastName")) if x)
        roles = [r.text.strip() for r in p.findall("relatedPersonRelationshipList/relationship") if r.text]
        if name:
            people.append({"name": name, "roles": roles, "note": _t(p, "relationshipClarification")})
    securities = []
    types = offering.find("typesOfSecuritiesOffered") if offering is not None else None
    if types is not None:
        labels = {
            "isEquityType": "equity", "isDebtType": "debt", "isOptionToAcquireType": "options or warrants",
            "isSecurityToBeAcquiredType": "securities to be acquired", "isPooledInvestmentFundType": "pooled investment fund interests",
            "isTenantInCommonType": "tenant-in-common interests", "isMineralPropertyType": "mineral property interests",
        }
        for tag, label in labels.items():
            if (_t(types, tag) or "").lower() == "true":
                securities.append(label)
        if other := _t(types, "descriptionOfOtherType"):
            securities.append(other)
    amounts = offering.find("offeringSalesAmounts") if offering is not None else None
    total_text = _t(amounts, "totalOfferingAmount")
    year = _t(issuer, "yearOfInc/value")
    return {
        "entity_type": _t(issuer, "entityType"),
        "jurisdiction": (_t(issuer, "jurisdictionOfInc") or "").title() or None,
        "year_incorporated": int(year) if year and year.isdigit() else None,
        "city": (_t(issuer, "issuerAddress/city") or "").title() or None,
        "state": _t(issuer, "issuerAddress/stateOrCountry"),
        "industry": _t(offering, "industryGroup/industryGroupType"),
        "fund_type": _t(offering, "industryGroup/investmentFundInfo/investmentFundType"),
        "revenue_range": _t(offering, "issuerSize/revenueRange"),
        "first_sale": _t(offering, "typeOfFiling/dateOfFirstSale/value"),
        "yet_to_occur": (_t(offering, "typeOfFiling/dateOfFirstSale/yetToOccur") or "").lower() == "true",
        "securities": securities,
        "business_combination": (_t(offering, "businessCombinationTransaction/isBusinessCombinationTransaction") or "").lower() == "true",
        "minimum_investment": _money(_t(offering, "minimumInvestmentAccepted")),
        "total_offering": _money(total_text),
        "total_offering_indefinite": (total_text or "").lower() == "indefinite",
        "total_sold": _money(_t(amounts, "totalAmountSold")),
        "total_remaining": _money(_t(amounts, "totalRemaining")),
        "investors": int(_t(offering, "investors/totalNumberAlreadyInvested") or 0) or None,
        "non_accredited": int(_t(offering, "investors/numberNonAccreditedInvestors") or 0) or None,
        "people": people,
    }


def fetch_form_d(http: httpx.Client, cik: str, adsh: str) -> dict:
    url = f"{ARCHIVE}/{cik}/{adsh.replace('-', '')}/primary_doc.xml"
    time.sleep(DOC_DELAY)
    try:
        r = http.get(url)
    except httpx.HTTPError as e:
        raise EdgarError(f"The filing could not be read ({type(e).__name__}).") from e
    if r.status_code >= 400:
        raise EdgarError(f"The filing answered with HTTP {r.status_code}.")
    try:
        return parse_form_d(r.text)
    except ET.ParseError as e:
        raise EdgarError("The filing's document could not be read.") from e
