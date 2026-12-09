"""Every draft is filed under potomac24.com categories when it is written."""

from app.services import p24_categories, writer

CATS = p24_categories.snapshot()


def test_writer_choice_is_kept_and_cleaned():
    article = writer._clean_article(
        {"body_md": "x", "category": "Business", "p24_categories": ["Real Estate", "business", "Not a section", 7]},
        set(),
    )
    # "Business" is Real Estate's parent, so only the more precise one stays; unknown names are dropped.
    assert writer.file_on_site(article, CATS) == ["Real Estate"]


def test_falls_back_to_the_general_topic():
    assert writer.file_on_site({"category": "Technology", "p24_categories": []}, CATS) == ["Tech – AI"]
    assert writer.file_on_site({"category": "Politics"}, CATS) == ["Community News"]


def test_prompt_lists_the_site_sections():
    text = writer._p24_instruction(CATS)
    assert "Community News > Maryland News" in text
    assert '"p24_categories"' in text
