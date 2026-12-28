"""All news is written the way potomac24.com writes it (the owner's choice, 2026-12-28): every writing prompt carries the
house rules, built-in prompts still on "AP style" or "Reuters style" move to them, edited prompts are read that way, and
every headline gets the site's capitals."""

import pytest

from app.models import Prompt, RawArticle, Source
from app.services import prompts_store, writer
from app.services.prompts_store import P24_STYLE, house_system
from app.services.writer import site_headline


def test_no_built_in_prompt_names_another_style():
    for key, text in prompts_store.DEFAULT_PROMPTS.items():
        assert not any(old in text for old in ("AP style", "AP headline", "Reuters", "sentence case")), key


def test_house_system_adds_the_rules_once_and_reads_ap_and_reuters_as_potomac24():
    out = house_system("Write the story. AP style. Neutral. Reuters headline style for titles.")
    assert out.startswith("Write the story. Potomac24 style. Neutral. Potomac24 headline style for titles.")
    assert out.count("POTOMAC24 STYLE") == 1 and P24_STYLE in out
    assert house_system(out) == out  # never twice


@pytest.mark.parametrize("old_style", ["AP", "Reuters"])
def test_every_built_in_prompt_in_an_old_style_moves_to_the_current_one(db, old_style):
    def is_old(text):
        return f"{old_style} style" in text or f"{old_style} headline" in text

    moved = [k for k, olds in prompts_store.PREVIOUS_DEFAULTS.items() if any(is_old(o) for o in olds)]
    assert {"writer", "transcript_writer", "opportunity_writer", "event_writer", "scoop_writer", "polish", "headlines",
            "house_style"} <= set(moved)
    for key in moved:
        db.add(Prompt(key=key, version=1, system=next(o for o in prompts_store.PREVIOUS_DEFAULTS[key] if is_old(o)), active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    for key in moved:
        active = prompts_store.get_active(db, key)
        assert active.version == 2 and active.system == prompts_store.DEFAULT_PROMPTS[key], key
    prompts_store.seed_defaults(db)  # idempotent
    assert prompts_store.get_active(db, "writer").version == 2


def test_an_edited_prompt_is_kept_but_written_in_potomac24_style(db, monkeypatch):
    db.add(Prompt(key="writer", version=4, system="Our own writer prompt. Reuters style, please.", active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    assert prompts_store.get_active(db, "writer").system == "Our own writer prompt. Reuters style, please."

    seen = {}

    class Router:
        def complete_json(self, task, system, user):
            seen["system"] = system
            return {"headline": "TEDCO intern earns master's degree", "body_md": "Maya Fisher earned a degree."}, "fake"

    monkeypatch.setattr(writer, "get_router", lambda: Router())
    raw = RawArticle(id=1, url="https://example.org/a", title="A", text="Maya Fisher earned a degree.",
                     facts={"facts": ["Maya Fisher earned a degree."]})
    raw.source = Source(name="Example", type="manual", url="https://example.org")
    article = writer.write_article(db, [raw])[0]
    assert seen["system"].startswith("Our own writer prompt. Potomac24 style, please.")
    assert "POTOMAC24 STYLE" in seen["system"]
    assert article["headline"] == "TEDCO Intern Earns Master's Degree"


@pytest.mark.parametrize(("wrote", "shown"), [
    ("Montgomery County hosts first minority-owned business forum with 300 attendees",
     "Montgomery County Hosts First Minority-Owned Business Forum with 300 Attendees"),
    ("bwtech@UMBC opens applications for 12-week business-to-business program",
     "bwtech@UMBC Opens Applications for 12-Week Business-to-Business Program"),
    ("Kendra Parlock calls partnership a bridge ‘built on trust’", "Kendra Parlock Calls Partnership a Bridge ‘Built on Trust’"),
    ("the 13th annual e-Fest returns to potomac24.com", "The 13th Annual e-Fest Returns to potomac24.com"),
    ("TEDCO’s venture funds invest $1.5 million in AI-driven medicAI", "TEDCO’s Venture Funds Invest $1.5 Million in AI-Driven medicAI"),
    ("D.C. startup ezVOLTz raises $2M", "D.C. Startup ezVOLTz Raises $2M"),
    ("Baltimore's space agency: a new era", "Baltimore's Space Agency: A New Era"),
    ("", ""),
])
def test_a_headline_gets_the_sites_capitals(wrote, shown):
    assert site_headline(wrote) == shown
    assert site_headline(shown) == shown
