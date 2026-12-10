from datetime import datetime, timezone

from app.services import pubdate

NOW = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)


def et(*args):
    return datetime(*args, tzinfo=pubdate.EASTERN).astimezone(timezone.utc)


def test_labelled_date_with_time():
    text = "By Jane Doe\nPublished Dec. 9, 2026 at 3:15 p.m.\n\nThe council voted on Tuesday..."
    assert pubdate.from_text(text, NOW) == et(2026, 12, 9, 15, 15)


def test_time_before_date_and_published_beats_updated():
    text = "Updated 9:02 AM EST, December 10, 2026. Posted 7:30 PM, December 9, 2026. Story text here."
    assert pubdate.from_text(text, NOW) == et(2026, 12, 9, 19, 30)


def test_dateline_date_only_is_midnight_eastern():
    when = pubdate.from_text("December 8, 2026\nThe county opened a new library branch.", NOW)
    assert when == et(2026, 12, 8) and not pubdate.has_time(when)


def test_event_dates_deep_in_story_and_future_dates_are_ignored():
    body = "The county opened a library. " * 20 + "It was first built on March 3, 2025."
    assert pubdate.from_text(body, NOW) is None
    assert pubdate.from_text("Published January 5, 2027", NOW) is None


def test_numeric_and_iso_forms():
    assert pubdate.from_text("Posted 12/09/2026 4:05 pm", NOW) == et(2026, 12, 9, 16, 5)
    assert pubdate.from_text("date: 2026-12-09T08:30", NOW) == et(2026, 12, 9, 8, 30)


def test_parse_ai_and_better():
    assert pubdate.parse_ai("2026-12-09T15:20", NOW) == et(2026, 12, 9, 15, 20)
    assert pubdate.parse_ai("2026-12-09T20:20:00Z", NOW) == et(2026, 12, 9, 15, 20)
    assert pubdate.parse_ai(None, NOW) is None and pubdate.parse_ai("yesterday", NOW) is None
    day = et(2026, 12, 9)
    assert pubdate.better(day, et(2026, 12, 9, 15, 20)) == et(2026, 12, 9, 15, 20)  # adds the time
    assert pubdate.better(day, et(2026, 12, 8, 15, 20)) == day  # different day: keep the metadata
    assert pubdate.better(et(2026, 12, 9, 10, 0), et(2026, 12, 9, 15, 20)) == et(2026, 12, 9, 10, 0)
    assert pubdate.better(None, day) == day
