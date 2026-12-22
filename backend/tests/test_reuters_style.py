"""All news is written in Reuters style (the client's choice, 2026-12-22): every writing prompt carries the Reuters
rules, built-in prompts still on "AP style" move to the Reuters ones, and edited prompts are read as Reuters style."""

from app.models import Prompt, RawArticle, Source
from app.services import prompts_store, writer
from app.services.prompts_store import REUTERS_STYLE, house_system


def test_no_built_in_prompt_says_ap_style():
    for key, text in prompts_store.DEFAULT_PROMPTS.items():
        assert "AP style" not in text and "AP headline" not in text, key


def test_house_system_adds_the_reuters_rules_once_and_reads_ap_as_reuters():
    out = house_system("Write the story. AP style. Neutral. AP headline style for titles.")
    assert "AP" not in out.replace("REUTERS", "")
    assert "Reuters style. Neutral. Reuters headline style" in out
    assert out.count("REUTERS STYLE") == 1 and REUTERS_STYLE in out
    assert house_system(out) == out  # never twice


def test_every_built_in_ap_prompt_moves_to_its_reuters_version(db):
    moved = [k for k, olds in prompts_store.PREVIOUS_DEFAULTS.items() if any("AP style" in o or "AP headline" in o for o in olds)]
    assert {"writer", "transcript_writer", "opportunity_writer", "event_writer", "scoop_writer", "polish", "headlines",
            "house_style"} <= set(moved)
    for key in moved:
        old = next(o for o in prompts_store.PREVIOUS_DEFAULTS[key] if "AP style" in o or "AP headline" in o)
        db.add(Prompt(key=key, version=1, system=old, active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    for key in moved:
        active = prompts_store.get_active(db, key)
        assert active.version == 2 and active.system == prompts_store.DEFAULT_PROMPTS[key], key
    prompts_store.seed_defaults(db)  # idempotent
    assert prompts_store.get_active(db, "writer").version == 2


def test_an_edited_prompt_is_kept_but_written_in_reuters_style(db, monkeypatch):
    db.add(Prompt(key="writer", version=4, system="Our own writer prompt. AP style, please.", active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    assert prompts_store.get_active(db, "writer").system == "Our own writer prompt. AP style, please."

    seen = {}

    class Router:
        def complete_json(self, task, system, user):
            seen["system"] = system
            return {"headline": "TEDCO intern earns master's degree", "body_md": "Maya Fisher earned a degree, TEDCO said."}, "fake"

    monkeypatch.setattr(writer, "get_router", lambda: Router())
    raw = RawArticle(id=1, url="https://example.org/a", title="A", text="Maya Fisher earned a degree.",
                     facts={"facts": ["Maya Fisher earned a degree."]})
    raw.source = Source(name="Example", type="manual", url="https://example.org")
    writer.write_article(db, [raw])
    assert seen["system"].startswith("Our own writer prompt. Reuters style, please.")
    assert "REUTERS STYLE" in seen["system"]
