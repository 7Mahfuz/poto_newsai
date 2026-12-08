"""USAspending.gov: new federal SBIR/STTR awards (government research money for small businesses) by state.

The public award search API needs no key. Awards are matched on the words SBIR or STTR in their description
(agencies write "SBIR PHASE I AWARD TO ..."), for companies located in the chosen states.
"""

from __future__ import annotations

import re
from datetime import date

import httpx

SEARCH_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
AWARD_PAGE = "https://www.usaspending.gov/award/"
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Description", "Awarding Agency", "Awarding Sub Agency",
          "Start Date", "generated_internal_id", "Recipient Location"]
TYPE_GROUPS = (["A", "B", "C", "D"], ["02", "03", "04", "05"])  # contracts, grants (the API wants them apart)
PAGE = 100
MAX_PAGES = 3


class AwardsError(Exception):
    pass


def _phase(text: str) -> str | None:
    m = re.search(r"\bPHASE\s+(III|II|I|3|2|1)\b", text.upper())
    if not m:
        return None
    return {"1": "I", "2": "II", "3": "III"}.get(m.group(1), m.group(1))


def _program(text: str) -> str:
    return "STTR" if "STTR" in text.upper() and "SBIR" not in text.upper() else "SBIR"


def parse_award(r: dict) -> dict | None:
    award_id = r.get("generated_internal_id") or r.get("Award ID")
    name = (r.get("Recipient Name") or "").strip()
    if not award_id or not name:
        return None
    loc = r.get("Recipient Location") or {}
    desc = (r.get("Description") or "").strip()
    return {
        "award_id": str(award_id),
        "piid": r.get("Award ID"),
        "company": name.title() if name.isupper() else name,
        "city": (loc.get("city_name") or "").title() or None,
        "state": loc.get("state_code"),
        "amount": r.get("Award Amount"),
        "description": desc[:1500],
        "agency": r.get("Awarding Agency"),
        "sub_agency": r.get("Awarding Sub Agency"),
        "start_date": r.get("Start Date"),
        "phase": _phase(desc),
        "program": _program(desc),
        "url": AWARD_PAGE + str(award_id),
    }


def sbir_awards(http: httpx.Client, states: list[str], start: date, end: date) -> list[dict]:
    out: dict[str, dict] = {}
    for types in TYPE_GROUPS:
        for page in range(1, MAX_PAGES + 1):
            body = {
                "filters": {
                    "keywords": ["SBIR", "STTR"],
                    "award_type_codes": types,
                    "recipient_locations": [{"country": "USA", "state": s} for s in states],
                    "time_period": [{"start_date": start.isoformat(), "end_date": end.isoformat(), "date_type": "new_awards_only"}],
                },
                "fields": FIELDS,
                "page": page,
                "limit": PAGE,
                "sort": "Start Date",
                "order": "desc",
            }
            try:
                r = http.post(SEARCH_URL, json=body, timeout=40)
            except httpx.HTTPError as e:
                raise AwardsError(f"USAspending could not be reached ({type(e).__name__}).") from e
            if r.status_code >= 400:
                raise AwardsError(f"USAspending answered with HTTP {r.status_code}.")
            data = r.json()
            for row in data.get("results") or []:
                award = parse_award(row)
                # The keyword search also matches words like "SBIRS" (a satellite program): keep real SBIR/STTR awards.
                if award and re.search(r"\b(SBIR|STTR)\b", award["description"].upper()):
                    out.setdefault(award["award_id"], award)
            if not (data.get("page_metadata") or {}).get("hasNext"):
                break
    return list(out.values())
