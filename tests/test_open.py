import pytest

from tests.pages import build
from tests.test_plan import PAGE, doc_of
from threads.errors import ThreadsError
from threads.notion.api import page_url
from threads.notion.sync import url_of_line


def line_of(text: str, line: str) -> int:
    return text.split("\n").index(line) + 1


def test_a_line_opens_its_block() -> None:
    built = build("Title", PAGE)
    doc, _ = doc_of(built)
    text = doc.markdown()
    assert url_of_line(doc, text, line_of(text, "Gamma.")) == (
        f"{page_url(built.page_id)}#{built.ids['Gamma.'].replace('-', '')}"
    )


def test_a_nested_line_opens_its_own_block() -> None:
    built = build("Title", PAGE)
    doc, _ = doc_of(built)
    text = doc.markdown()
    assert url_of_line(doc, text, line_of(text, "  - nested")) == (
        f"{page_url(built.page_id)}#{built.ids['nested'].replace('-', '')}"
    )


def test_the_title_opens_the_page() -> None:
    built = build("Title", PAGE)
    doc, _ = doc_of(built)
    text = doc.markdown()
    assert url_of_line(doc, text, line_of(text, "# Title")) == page_url(built.page_id)


def test_a_line_moved_by_edits_above_it_opens_its_block() -> None:
    built = build("Title", PAGE)
    doc, _ = doc_of(built)
    text = doc.markdown().replace("Gamma.", "New.\n\nGamma.")
    assert url_of_line(doc, text, line_of(text, "Gamma.")) == (
        f"{page_url(built.page_id)}#{built.ids['Gamma.'].replace('-', '')}"
    )


def test_an_edited_line_is_refused() -> None:
    built = build("Title", PAGE)
    doc, _ = doc_of(built)
    text = doc.markdown().replace("Gamma.", "Gamma, edited.")
    with pytest.raises(ThreadsError, match="edited since"):
        url_of_line(doc, text, line_of(text, "Gamma, edited."))
