import pytest

from tests.pages import B, Built, build
from threads.notion.api import Tree
from threads.notion.parse import mark_read_only
from threads.notion.plan import Delete, Insert, Refused, Update, plan
from threads.notion.render import Document, render

URL = "https://www.notion.so/page"

PAGE = [
    B("text", "Alpha has a comment.", threads=["comment"]),
    B("text", "Beta has a block comment.", threads=["block"]),
    B("text", "Gamma."),
    B("toggle", "A toggle", [B("text", "Inside the toggle.")]),
    B("bulleted_list", "item one", [B("bulleted_list", "nested")]),
    B("bulleted_list", "item two"),
    B("code", "print(1)", props={"language": [["Python"]]}),
    B("text", [["‣", [["u", "someone"]]], [" mentioned"]]),
    B("image", props={"source": [["attachment:x:d.png"]]}),
    B(
        "toggle",
        "d2 source",
        [B("code", "a -> b", props={"language": [["Plain Text"]]})],
    ),
]


def doc_of(built: Built) -> tuple[Document, Tree]:
    tree = built.tree()
    doc = render(tree, URL)
    mark_read_only(doc)
    return doc, tree


def plan_edit(edit: dict[str, str], page: list[B] = PAGE) -> list:
    built = build("Title", page)
    doc, tree = doc_of(built)
    text = doc.markdown()
    for old, new in edit.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return plan(doc, text, doc, tree).ops


def test_an_unedited_file_pushes_nothing() -> None:
    assert plan_edit({}) == []


def test_the_page_renders_as_markdown() -> None:
    doc, _ = doc_of(build("Title", PAGE))
    assert doc.markdown() == (
        "---\nnotion-url: https://www.notion.so/page\n---\n\n# Title\n\n"
        "Alpha has a comment.\n\nBeta has a block comment.\n\nGamma.\n\n"
        "<details><summary>A toggle</summary>\n\nInside the toggle.\n\n</details>\n\n"
        "- item one\n  - nested\n- item two\n\n```python\nprint(1)\n```\n\n"
        "‣ mentioned\n\n```d2\na -> b\n```\n"
    )


def test_an_edit_to_one_block_updates_it() -> None:
    [op] = plan_edit({"Gamma.": "Gamma, **edited**."})
    assert isinstance(op, Update)
    assert op.title == [["Gamma, "], ["edited", [["b"]]], ["."]]


def test_an_edit_keeps_a_comment_on_its_text() -> None:
    [op] = plan_edit({"Alpha has a comment.": "Alpha still has a comment!"})
    assert isinstance(op, Update) and op.threads == 1
    assert op.title[1][0] == "comment" and op.title[1][1][0][0] == "m"


def test_an_edit_dropping_a_comments_text_is_refused() -> None:
    with pytest.raises(Refused) as e:
        plan_edit({"Alpha has a comment.": "Alpha has nothing."})
    assert str(e.value) == (
        "Couldn't push line 7: it changes 'comment', which has a comment on it. "
        "Make this edit in Notion"
    )


def test_deleting_a_block_with_a_comment_thread_is_refused() -> None:
    with pytest.raises(Refused) as e:
        plan_edit({"Beta has a block comment.\n\n": ""})
    assert str(e.value) == (
        "Couldn't push: it deletes line 9, which has a comment on it. "
        "Delete the comment in Notion first"
    )


def test_deleting_a_block_without_threads_deletes_it() -> None:
    [op] = plan_edit({"Gamma.\n\n": ""})
    assert isinstance(op, Delete)


def test_new_paragraphs_are_inserted_after_the_block_above() -> None:
    built = build("Title", PAGE)
    doc, tree = doc_of(built)
    text = doc.markdown().replace("Gamma.\n", "Gamma.\n\nNew one.\n\nNew two.\n")
    first, second = plan(doc, text, doc, tree).ops
    assert isinstance(first, Insert) and first.after == built.ids["Gamma."]
    assert isinstance(second, Insert) and second.after_insert is first


def test_a_paragraph_added_inside_a_toggle_goes_in_the_toggle() -> None:
    built = build("Title", PAGE)
    doc, tree = doc_of(built)
    text = doc.markdown().replace(
        "Inside the toggle.\n", "Inside the toggle.\n\nAlso inside.\n"
    )
    [op] = plan(doc, text, doc, tree).ops
    assert isinstance(op, Insert)
    assert op.parent == built.ids["A toggle"]
    assert op.after == built.ids["Inside the toggle."]


def test_an_item_added_to_a_list_goes_after_the_item() -> None:
    built = build("Title", PAGE)
    doc, tree = doc_of(built)
    text = doc.markdown().replace("- item two\n", "- item two\n- item three\n")
    [op] = plan(doc, text, doc, tree).ops
    assert isinstance(op, Insert) and op.new.kind == "bulleted_list"
    assert op.parent == built.page_id and op.after == built.ids["item two"]


def test_a_nested_item_added_goes_under_its_parent_item() -> None:
    built = build("Title", PAGE)
    doc, tree = doc_of(built)
    text = doc.markdown().replace("  - nested\n", "  - nested\n  - nested two\n")
    [op] = plan(doc, text, doc, tree).ops
    assert isinstance(op, Insert)
    assert op.parent == built.ids["item one"] and op.after == built.ids["nested"]


def test_editing_a_diagram_updates_it() -> None:
    [op] = plan_edit({"a -> b": "a -> c"})
    assert isinstance(op, Update) and op.view.kind == "d2"
    assert op.title == [["a -> c"]]


def test_editing_a_block_with_a_mention_is_refused() -> None:
    with pytest.raises(Refused, match="Make this edit in Notion$"):
        plan_edit({"‣ mentioned": "‣ mentioned again"})


def test_editing_a_toggles_title_updates_it() -> None:
    [op] = plan_edit(
        {"<summary>A toggle</summary>": "<summary>A renamed toggle</summary>"}
    )
    assert isinstance(op, Update) and op.title == [["A renamed toggle"]]


def test_editing_the_title_updates_the_page_title() -> None:
    [op] = plan_edit({"# Title": "# New title"})
    assert isinstance(op, Update) and op.title == [["New title"]]


def test_editing_the_frontmatter_is_refused() -> None:
    with pytest.raises(Refused) as e:
        plan_edit({"notion-url: https://www.notion.so/page": "notion-url: x"})
    assert (
        str(e.value) == "Couldn't push: the frontmatter has changed. Undo that change"
    )


def test_a_block_changed_in_notion_since_the_pull_is_refused() -> None:
    built = build("Title", PAGE)
    pulled, _ = doc_of(built)
    built.records["block"][built.ids["Gamma."]]["properties"]["title"] = [["Gamma!"]]
    now, tree = doc_of(built)
    text = pulled.markdown().replace("Gamma.", "Gamma, edited.")
    with pytest.raises(Refused) as e:
        plan(pulled, text, now, tree)
    assert str(e.value) == (
        "Couldn't push line 11: it has changed in Notion since your pull. "
        "Commit, pull, and redo your edit"
    )


def test_a_change_in_notion_to_another_block_is_kept() -> None:
    built = build("Title", PAGE)
    pulled, _ = doc_of(built)
    built.records["block"][built.ids["Gamma."]]["properties"]["title"] = [["Gamma!"]]
    now, tree = doc_of(built)
    text = pulled.markdown().replace(
        "Alpha has a comment.", "Alpha has a comment, edited."
    )
    [op] = plan(pulled, text, now, tree).ops
    assert isinstance(op, Update) and op.view.id == built.ids["Alpha has a comment."]


def test_a_paragraph_marked_toggleable_is_a_paragraph() -> None:
    """Notion ignores `toggleable` on a paragraph; only headings toggle."""
    page = [
        B(
            "text",
            "Shows a diagram.",
            [B("text", "Child.")],
            format={"toggleable": True},
        ),
        B("text", "After."),
    ]
    doc, _ = doc_of(build("Title", page))
    assert doc.markdown().endswith("# Title\n\nShows a diagram.\n\nChild.\n\nAfter.\n")


def test_the_plan_lists_changes_by_block_and_diffs_the_file() -> None:
    from threads.notion.sync import describe, file_diff

    built = build("Title", PAGE)
    doc, tree = doc_of(built)
    text = doc.markdown().replace("Gamma.", "Gamma, edited.")
    the_plan = plan(doc, text, doc, tree)
    assert describe(doc, the_plan) == ["Update text at line 11"]
    diff = file_diff(doc, text, "doc.md")
    assert diff[:3] == ["--- a/doc.md", "+++ b/doc.md", "@@ -8,7 +8,7 @@"]
    assert "-Gamma." in diff and "+Gamma, edited." in diff


def test_a_toggle_holding_only_code_after_an_image_is_the_images_source() -> None:
    """Whatever the toggle's title: the page's structure says it's the source."""
    page = [
        B("image", props={"source": [["attachment:x:d.png"]]}),
        B(
            "toggle",
            "anything",
            [B("code", "x -> y", props={"language": [["Plain Text"]]})],
        ),
    ]
    doc, _ = doc_of(build("Title", page))
    assert doc.markdown().endswith("# Title\n\n```d2\nx -> y\n```\n")
