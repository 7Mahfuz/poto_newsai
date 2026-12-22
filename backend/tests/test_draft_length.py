"""Every draft is at least 700-800 words, 900-1,000 when the sources are detailed (the client's rule, 2026-12-22).
Thin sources are filled out with general background (the owner's choice), which the writer lists: the fact check
doesn't fail the draft for it, and the Review page shows it for the editors to verify."""

import json

from app.models import Prompt, RawArticle
from app.services import prompts_store, writer
from app.services.extract import PAGE_MARK
from tests.test_api_compose import ORIGINAL_BODY, FakeProvider, fake_llm, two_stories  # noqa: F401 - fixtures

BACKGROUND = "TEDCO is Maryland's state-backed fund for technology startups."


def _raw(url: str, text: str) -> RawArticle:
    return RawArticle(url=url, title="t", text=text)


def test_short_sources_get_700_800_words_and_detailed_ones_900_1000():
    full = "The fund backed 40 companies in Baltimore and Columbia last year, its report said. " * 25  # ~2,100 chars
    post = _raw("https://www.linkedin.com/posts/tedco_x", "TEDCO opened its new fund today. " * 3)
    assert writer.draft_length([post]) == (700, 800)
    assert writer.draft_length([_raw("https://a.test/1", full), post]) == (700, 800)
    assert writer.draft_length([_raw(f"https://a.test/{i}", full) for i in range(3)]) == (900, 1000)
    two_long = [_raw("https://a.test/1", full * 2), _raw("https://b.test/1", full * 2)]
    assert writer.draft_length(two_long) == (900, 1000)
    report = _raw("https://tedco.test/report.pdf", f"{PAGE_MARK}\nImpact report 2026")
    assert writer.draft_length([post, report]) == (900, 1000)
    # A person's profile is who they are, not the news: it doesn't make the sources detailed.
    profiles = [_raw(f"https://www.linkedin.com/in/person-{i}", full) for i in range(3)]
    assert writer.draft_length([post, *profiles]) == (700, 800)


def test_every_draft_asks_for_the_length_and_allows_only_general_background(api, fake_llm, two_stories):  # noqa: F811
    a, b = two_stories["a"], two_stories["b"]
    assert api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).status_code == 201
    asked = fake_llm.writer_inputs[-1]
    assert "LENGTH: body_md must be 700-800 words, never fewer than 700" in asked and asked.count("LENGTH:") == 1
    assert "GENERAL BACKGROUND" in asked and "Never invent anything about this news" in asked
    # The editor's own length in the note still wins (Brief), and is the one the note gives.
    api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id], "tone": "brief"})
    asked = fake_llm.writer_inputs[-1]
    assert "250-350 words" in asked and "If the EDITOR NOTE asks for another length, use that one" in asked


class BackgroundWriter(FakeProvider):
    """The writer adds a background sentence and lists it; the fact check's input is kept."""

    def __init__(self):
        super().__init__()
        self.factcheck_inputs: list[str] = []

    def complete(self, system, user, **kw):
        if "senior news editor" in system:
            self.writer_inputs.append(user)
            return json.dumps({
                "headline": "State budget lifts school funding", "dek": "d", "body_md": f"{ORIGINAL_BODY}\n\n{BACKGROUND}",
                "summary": "s", "key_points": ["k"], "category": "Politics", "tags": ["schools"], "fact_map": [],
                "background": [BACKGROUND, "A sentence the writer never put in the story."],
            })
        if "fact-checker" in system:
            self.factcheck_inputs.append(user)
        return super().complete(system, user, **kw)


def test_background_is_told_to_the_fact_check_and_kept_for_the_editors(api, db, monkeypatch, two_stories):  # noqa: F811
    from app.services.llm.router import LLMRouter

    fake = BackgroundWriter()
    monkeypatch.setattr(writer, "get_router", lambda: LLMRouter({"gemini": fake}, {}))
    monkeypatch.setattr(writer.images, "find_candidates", lambda q, refs, people=(): [])
    a, b = two_stories["a"], two_stories["b"]
    draft = api.post("/api/stories/compose", json={"raw_article_ids": [a.id, b.id]}).json()
    assert draft["fact_check"]["background"] == [BACKGROUND]  # only what is really in the story
    assert "GENERAL BACKGROUND" in fake.factcheck_inputs[-1] and BACKGROUND in fake.factcheck_inputs[-1]
    assert "never put in the story" not in fake.factcheck_inputs[-1]

    # Re-run checks after an edit that keeps the background: still known as background.
    api.patch(f"/api/articles/{draft['id']}", json={"body_md": f"Edited lead.\n\n{BACKGROUND}"})
    checked = api.post(f"/api/articles/{draft['id']}/recheck").json()
    assert checked["fact_check"]["background"] == [BACKGROUND]
    # ...and after an edit that removed it, it is gone from the list.
    api.patch(f"/api/articles/{draft['id']}", json={"body_md": "Only the news now."})
    checked = api.post(f"/api/articles/{draft['id']}/recheck").json()
    assert "background" not in checked["fact_check"]


def test_the_old_built_in_prompts_move_to_the_new_lengths(db):
    old = prompts_store._before_lengths(prompts_store.DEFAULT_PROMPTS["writer"])
    assert "350-600 words" in old and "700-800 words" not in old
    db.add(Prompt(key="writer", version=1, system=old, active=True))
    edited = prompts_store._before_lengths(prompts_store.DEFAULT_PROMPTS["event_writer"]) + "\nHouse rule: name the venue."
    db.add(Prompt(key="event_writer", version=1, system=edited, active=True))
    db.commit()
    prompts_store.seed_defaults(db)
    assert "700-800 words" in prompts_store.get_active(db, "writer").system
    assert prompts_store.get_active(db, "event_writer").system == edited  # an editor's own prompt is left alone
