"""GitHub issues: pulled to a Markdown file with their comments, pushed back, and
mapped to the parts of the issue's web page for the Chrome extension."""

import copy
import subprocess
from pathlib import Path

import pytest

from threads import backend
from threads.errors import ThreadsError
from threads.github.api import Issue, IssueRef, Post, normalize_body
from threads.github.backend import GitHubBackend
from threads.github.blocks import Block, blocks, similar

URL = "https://github.com/acme/log/issues/7"

ISSUE = Issue(
    url=URL,
    title="Notes",
    posts=[
        Post("issue", "dan", "Intro paragraph.\n\n- item one\n- item two"),
        Post("101", "dan", "# Entry\n\nFirst comment."),
        Post("102", "alice", "Alice's comment."),
    ],
)

PULLED = """\
---
github-url: https://github.com/acme/log/issues/7
---

# Notes

<!-- issue by @dan -->

Intro paragraph.

- item one
- item two

<!-- comment 101 by @dan -->

# Entry

First comment.

<!-- comment 102 by @alice -->

Alice's comment.
"""


class FakeGitHub:
    """GitHub, holding one issue."""

    def __init__(self, issue: Issue, viewer: str = "dan") -> None:
        self.remote = copy.deepcopy(issue)
        self.login = viewer
        self.writes: list[tuple[str, str]] = []

    def issue(self, ref: IssueRef) -> Issue:
        assert ref.url == self.remote.url
        return copy.deepcopy(self.remote)

    def viewer(self) -> str:
        return self.login

    def update_title(self, ref: IssueRef, title: str) -> None:
        self.writes.append(("title", title))
        self.remote.title = title

    def update_post(self, ref: IssueRef, post_id: str, body: str) -> None:
        self.writes.append((post_id, body))
        [post] = [p for p in self.remote.posts if p.id == post_id]
        post.body = body


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def pulled(repo: Path, issue: Issue = ISSUE) -> tuple[GitHubBackend, FakeGitHub, Path]:
    github = FakeGitHub(issue)
    b = GitHubBackend(github)
    file = repo / "issue.md"
    b.pull(URL, file, True)
    return b, github, file


def line_of(file: Path, line: str) -> int:
    return file.read_text().split("\n").index(line) + 1


def test_an_issue_url_is_a_github_page() -> None:
    b = backend.for_url("https://github.com/Acme/Log/issues/7?x=1#issuecomment-101")
    assert isinstance(b, GitHubBackend)
    assert b.page_key("https://github.com/Acme/Log/issues/7#issuecomment-101") == (
        b.page_key(URL)
    )
    assert b.page_key("https://github.com/acme/log/issues/8") != b.page_key(URL)


@pytest.mark.parametrize(
    "url",
    ["https://github.com/acme/log/pull/7", "https://example.com/acme/log/issues/7"],
)
def test_other_pages_are_web_pages(url: str) -> None:
    from threads.web import WebPageBackend

    assert isinstance(backend.for_url(url), WebPageBackend)


def test_what_is_not_a_web_page_is_refused() -> None:
    with pytest.raises(ThreadsError, match="web pages"):
        backend.for_url("file:///tmp/notes.html")


def test_a_body_from_github_has_unix_line_endings_and_no_blank_lines_around_it() -> (
    None
):
    assert normalize_body("\r\nOne\r\n\r\nTwo\r\n\r\n") == "One\n\nTwo"
    assert normalize_body(None) == ""


def test_pull_writes_the_title_body_and_comments(repo: Path) -> None:
    _, _, file = pulled(repo)
    assert file.read_text() == PULLED


def test_a_pulled_file_is_known_by_its_url(repo: Path) -> None:
    _, _, file = pulled(repo)
    b, url = backend.for_file(file)
    assert isinstance(b, GitHubBackend)
    assert url == URL


def test_an_issue_with_no_description_has_an_empty_body(repo: Path) -> None:
    issue = copy.deepcopy(ISSUE)
    issue.posts[0].body = ""
    _, _, file = pulled(repo, issue)
    assert "<!-- issue by @dan -->\n\n<!-- comment 101 by @dan -->" in file.read_text()


def test_pull_refuses_a_post_with_a_line_like_a_marker(repo: Path) -> None:
    issue = copy.deepcopy(ISSUE)
    issue.posts[2].body = "Quoting:\n<!-- comment 101 by @dan -->"
    with pytest.raises(ThreadsError, match="comment 102"):
        pulled(repo, issue)


def test_push_writes_an_edited_comment_and_rewrites_the_file(repo: Path) -> None:
    b, github, file = pulled(repo)
    file.write_text(
        file.read_text().replace("First comment.", "First comment, edited.")
    )

    b.push(file, True, False)

    assert github.writes == [("101", "# Entry\n\nFirst comment, edited.")]
    assert file.read_text() == PULLED.replace(
        "First comment.", "First comment, edited."
    )
    assert b.pulled_markdown(file) == file.read_text()


def test_push_writes_an_edited_title_and_issue_body(repo: Path) -> None:
    b, github, file = pulled(repo)
    file.write_text(
        file.read_text()
        .replace("# Notes", "# Better notes")
        .replace("item two", "item 2")
    )

    b.push(file, True, False)

    assert github.writes == [
        ("title", "Better notes"),
        ("issue", "Intro paragraph.\n\n- item one\n- item 2"),
    ]


def test_push_with_no_edits_writes_nothing(repo: Path) -> None:
    b, github, file = pulled(repo)
    b.push(file, True, False)
    assert github.writes == []


def test_a_dry_run_writes_nothing(repo: Path) -> None:
    b, github, file = pulled(repo)
    file.write_text(file.read_text().replace("First comment.", "Edited."))
    b.push(file, True, True)
    assert github.writes == []


def test_push_refuses_to_overwrite_a_post_changed_on_github_since_the_pull(
    repo: Path,
) -> None:
    b, github, file = pulled(repo)
    github.remote.posts[1].body = "# Entry\n\nChanged on GitHub."
    file.write_text(
        file.read_text().replace("First comment.", "Edited.").replace("item two", "2")
    )

    with pytest.raises(ThreadsError, match="changed on GitHub since"):
        b.push(file, True, False)
    assert github.writes == []


def test_push_refuses_to_overwrite_a_title_changed_on_github_since_the_pull(
    repo: Path,
) -> None:
    b, github, file = pulled(repo)
    github.remote.title = "Renamed on GitHub"
    file.write_text(file.read_text().replace("# Notes", "# Better notes"))

    with pytest.raises(ThreadsError, match="changed on GitHub since"):
        b.push(file, True, False)
    assert github.writes == []


def test_push_refuses_to_edit_someone_elses_comment(repo: Path) -> None:
    b, github, file = pulled(repo)
    file.write_text(file.read_text().replace("Alice's comment.", "Alice's, edited."))

    with pytest.raises(ThreadsError, match="@alice"):
        b.push(file, True, False)
    assert github.writes == []


def test_push_refuses_edits_to_the_lines_that_start_each_comment(repo: Path) -> None:
    b, github, file = pulled(repo)
    file.write_text(file.read_text().replace("<!-- comment 102 by @alice -->\n\n", ""))

    with pytest.raises(ThreadsError, match="lines that start each comment"):
        b.push(file, True, False)
    assert github.writes == []


def test_a_line_opens_its_post(repo: Path) -> None:
    b, _, file = pulled(repo)
    assert b.url_of_line(file, line_of(file, "First comment.")) == (
        f"{URL}#issuecomment-101"
    )
    assert b.url_of_line(file, line_of(file, "- item one")) == URL


BODY = """\
# Heading

Para line one
continues here.

- tight one
- tight two
  - nested

1. loose

2. loose two

```python
code
```

| a | b |
|---|---|
| 1 | 2 |

- [ ] task
- [x] done"""


def test_blocks_are_the_parts_of_a_post_that_hold_text_in_page_order() -> None:
    assert blocks(BODY) == [
        Block(0, 1, "Heading"),
        Block(2, 4, "Para line one continues here."),
        Block(5, 6, "tight one"),
        Block(6, 7, "tight two"),
        Block(7, 8, "nested"),
        Block(9, 10, "loose"),
        Block(11, 12, "loose two"),
        Block(13, 16, "code"),
        Block(17, 18, "a b"),
        Block(19, 20, "1 2"),
        Block(21, 22, "task"),
        Block(22, 23, "done"),
    ]


def test_similar_text_allows_what_github_changes_in_rendering() -> None:
    """A block's text as `blocks` gives it, against the text GitHub's page shows."""
    assert similar("See #12 and the docs.", "See #12 and the docs.")
    commit = "https://github.com/acme/log/commit/6d9a7abf06c823f2b9e3"
    [block] = blocks(f"Fixed in {commit} today, see the notes.")
    assert similar(block.text, "Fixed in 6d9a7ab today, see the notes.")
    assert not similar("Entirely different words here", "Nothing in common at all")
    assert not similar("First comment.", "")
    assert similar("", "")


def anchor(post: str, index: int, text: str) -> dict[str, object]:
    return {"post": post, "index": index, "text": text}


def test_a_part_of_the_page_is_on_the_line_it_wrote(repo: Path) -> None:
    b, _, file = pulled(repo)
    assert b.line_of_anchor(file, anchor("101", 1, "First comment.")) == line_of(
        file, "First comment."
    )
    assert b.line_of_anchor(file, anchor("issue", 2, "item two")) == line_of(
        file, "- item two"
    )
    assert b.line_of_anchor(file, anchor("title", 0, "Notes")) == line_of(
        file, "# Notes"
    )


def test_a_part_of_the_page_follows_edits_above_its_line(repo: Path) -> None:
    b, _, file = pulled(repo)
    file.write_text(
        file.read_text().replace("Intro paragraph.", "New.\n\nIntro paragraph.")
    )
    assert b.line_of_anchor(file, anchor("101", 1, "First comment.")) == line_of(
        file, "First comment."
    )


def test_a_part_of_the_page_whose_line_was_edited_is_refused(repo: Path) -> None:
    b, _, file = pulled(repo)
    file.write_text(file.read_text().replace("First comment.", "Edited."))
    with pytest.raises(ThreadsError, match="edited since"):
        b.line_of_anchor(file, anchor("101", 1, "First comment."))


def test_a_part_of_the_page_changed_on_github_since_the_pull_is_refused(
    repo: Path,
) -> None:
    b, _, file = pulled(repo)
    with pytest.raises(ThreadsError, match="changed on GitHub since"):
        b.line_of_anchor(file, anchor("101", 1, "Something else entirely now"))
    with pytest.raises(ThreadsError, match="pull"):
        b.line_of_anchor(file, anchor("101", 9, "First comment."))
    with pytest.raises(ThreadsError, match="pull"):
        b.line_of_anchor(file, anchor("999", 0, "First comment."))


def test_a_line_is_on_the_part_of_the_page_that_wrote_it(repo: Path) -> None:
    b, _, file = pulled(repo)
    file.write_text(
        file.read_text().replace("Intro paragraph.", "New.\n\nIntro paragraph.")
    )
    assert b.anchor_of_line(file, line_of(file, "- item two")) == anchor(
        "issue", 2, "item two"
    )
    assert b.anchor_of_line(file, line_of(file, "First comment.")) == anchor(
        "101", 1, "First comment."
    )
    assert b.anchor_of_line(file, line_of(file, "# Notes")) == anchor(
        "title", 0, "Notes"
    )


def test_an_edited_line_or_a_marker_is_on_no_part_of_the_page(repo: Path) -> None:
    b, _, file = pulled(repo)
    file.write_text(file.read_text().replace("First comment.", "Edited."))
    assert b.anchor_of_line(file, line_of(file, "Edited.")) is None
    assert b.anchor_of_line(file, line_of(file, "<!-- comment 101 by @dan -->")) is None
