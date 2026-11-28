from datetime import datetime, timezone

from app.services.fetch.calendar import parse_ics

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

ICS = "\r\n".join([
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "BEGIN:VEVENT",
    "UID:pitch-1",
    "SUMMARY:Baltimore Founders Pitch Night",
    "DTSTART;TZID=America/New_York:20261210T180000",
    "DTEND;TZID=America/New_York:20261210T200000",
    r"LOCATION:Spark Baltimore\, 8 Market Pl\, Baltimore\, MD 21202",
    r"DESCRIPTION:Five startups pitch to local investors.\nRSVP: https://lu.ma/pitch-night-",
    " baltimore",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:summit",
    "SUMMARY:DC Tech Summit",
    "DTSTART;VALUE=DATE:20261205",
    r"LOCATION:Washington\, DC",
    "URL:https://example.org/summit",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:old",
    "SUMMARY:Already happened",
    "DTSTART:20261101T150000Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:cancel",
    "SUMMARY:Called off",
    "STATUS:CANCELLED",
    "DTSTART:20261220T150000Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:nyc",
    "SUMMARY:New York meetup",
    "DTSTART:20261203T230000Z",
    r"LOCATION:Brooklyn\, NY",
    "END:VEVENT",
    "END:VCALENDAR",
])


def test_upcoming_events_soonest_first_with_links_and_times():
    items = parse_ics(ICS, "https://lu.ma/ics/demo", now=NOW)
    assert [i.title for i in items] == ["New York meetup", "DC Tech Summit", "Baltimore Founders Pitch Night"]
    pitch = items[-1]
    assert pitch.url == "https://lu.ma/pitch-night-baltimore"  # unfolded line, link taken from the description
    assert pitch.extra["event_start"] == "2026-12-10T18:00:00-05:00"
    assert pitch.extra["event_region"] == "MD"
    assert pitch.summary.startswith("Spark Baltimore, 8 Market Pl, Baltimore, MD 21202")
    summit = items[1]
    assert summit.url == "https://example.org/summit"
    assert summit.extra["event_start"] == "2026-12-05T00:00:00+00:00"  # all-day: shown as that date


def test_region_filter_and_fallback_url():
    items = parse_ics(ICS, "https://lu.ma/ics/demo", regions={"MD", "DC"}, now=NOW)
    assert [i.extra["event_region"] for i in items] == ["DC", "MD"]
    no_link = parse_ics(ICS.replace("URL:https://example.org/summit\r\n", ""), "https://lu.ma/ics/demo", now=NOW)
    assert any(i.url == "https://lu.ma/ics/demo#summit" for i in no_link)
