"""Any other web page: threads on it live in the repo of the conversation the person
is having with an agent, in a file for the page that records each part of the page
they commented on, and what the page showed there, for the agent."""

import base64
import hashlib
import json
from pathlib import Path

import pytest

from tests.test_browser import commit_all, delta, git_repo
from threads import backend
from threads.browser import Host
from threads.errors import ThreadsError
from threads.web import WebPageBackend

URL = "https://news.ycombinator.com/item?id=123#456"
PAGE = "https://news.ycombinator.com/item?id=123"


def anchor(
    exact: str, prefix: str = "said: ", suffix: str = " Then"
) -> dict[str, object]:
    return {
        "quote": {"exact": exact, "prefix": prefix, "suffix": suffix},
        "selector": "#456 > td > div.comment",
        "context": {
            "title": "Ask HN: Durable agents?",
            "ancestors": ["div.comment", "td.default", "tr#456.athing.comtr"],
            "html": f"<div class='comment'>{exact}</div>",
        },
    }


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def image_anchor(data: bytes | None = PNG) -> dict[str, object]:
    image: dict[str, str] = {"url": "https://example.com/table.png?w=1080"}
    if data is not None:
        image |= {"type": "image/png", "data": base64.b64encode(data).decode()}
    return {
        "image": "https://example.com/table.png",
        "selector": "#main > figure > img",
        "context": {
            "title": "Ask HN: Durable agents?",
            "ancestors": ["img", "figure", "main#main"],
            "html": '<img src="https://example.com/table.png" alt="A table">',
            "alt": "A table",
            "image": image,
        },
    }


def line_of(file: Path, line: str) -> int:
    return file.read_text().split("\n").index(line) + 1


def test_any_other_web_page_is_a_web_page() -> None:
    b = backend.for_url(URL)
    assert isinstance(b, WebPageBackend)
    assert b.page_key(URL) == b.page_key(PAGE)
    assert b.page_key(URL) != b.page_key("https://news.ycombinator.com/item?id=124")


def test_a_comment_records_the_part_of_the_page_and_is_on_its_quote(
    tmp_path: Path,
) -> None:
    file = tmp_path / "page.md"
    b = WebPageBackend()
    b.start_file(URL, file, anchor("Durable execution is overrated."))

    line = b.line_of_anchor(file, anchor("Durable execution is overrated."))

    text = file.read_text()
    assert text.split("\n")[line - 1] == "> Durable execution is overrated."
    assert f"page-url: {PAGE}" in text
    assert "# Ask HN: Durable agents?" in text
    assert "tr#456.athing.comtr" in text
    assert b.pulled_url({"page-url": PAGE}) == PAGE


def test_a_part_commented_on_again_is_on_the_same_line(tmp_path: Path) -> None:
    file = tmp_path / "page.md"
    b = WebPageBackend()
    b.start_file(URL, file, anchor("One."))
    first = b.line_of_anchor(file, anchor("One."))
    second = b.line_of_anchor(file, anchor("Two."))
    assert b.line_of_anchor(file, anchor("One.")) == first
    assert second != first


def test_a_line_is_on_the_part_of_the_page_its_section_records(tmp_path: Path) -> None:
    file = tmp_path / "page.md"
    b = WebPageBackend()
    b.start_file(URL, file, anchor("One."))
    b.line_of_anchor(file, anchor("One."))
    b.line_of_anchor(file, anchor("Two.", prefix="x", suffix="y"))

    found = b.anchor_of_line(file, line_of(file, "> Two."))

    assert found == {
        "quote": {"exact": "Two.", "prefix": "x", "suffix": "y"},
        "selector": "#456 > td > div.comment",
    }
    assert b.anchor_of_line(file, line_of(file, "# Ask HN: Durable agents?")) is None


def test_a_comment_on_an_image_saves_the_image_beside_the_file_for_the_agent(
    tmp_path: Path,
) -> None:
    file = tmp_path / "page.md"
    b = WebPageBackend()
    b.start_file(URL, file, image_anchor())

    line = b.line_of_anchor(file, image_anchor())

    lines = file.read_text().split("\n")
    assert lines[line - 1] == "> Image: A table"
    saved = f"page/{hashlib.sha256(PNG).hexdigest()[:16]}.png"
    assert f"![A table]({saved})" in lines
    assert (tmp_path / saved).read_bytes() == PNG
    assert "- Image: https://example.com/table.png?w=1080" in lines
    assert b.line_of_anchor(file, image_anchor()) == line
    assert b.anchor_of_line(file, line) == {
        "image": "https://example.com/table.png",
        "selector": "#main > figure > img",
    }


def test_a_comment_on_an_image_that_could_not_be_downloaded_is_refused(
    tmp_path: Path,
) -> None:
    file = tmp_path / "page.md"
    b = WebPageBackend()
    b.start_file(URL, file, image_anchor(None))
    with pytest.raises(ThreadsError, match="Couldn.t download the image"):
        b.line_of_anchor(file, image_anchor(None))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    assert "--json" in delta(tmp_path, "show", "--help")
    repo = git_repo(tmp_path / "conversation")
    (repo / "README.md").write_text("A conversation.\n")
    commit_all(repo)
    return repo


def test_a_comment_on_a_page_starts_its_file_in_the_conversations_repo(
    tmp_path: Path, repo: Path
) -> None:
    host = Host(tmp_path)
    a = anchor("Durable execution is overrated.")

    response = host.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": a,
            "body": "Is it?",
            "repo": str(repo),
        }
    )

    [thread] = response["threads"]
    assert thread["anchor"] == {"quote": a["quote"], "selector": a["selector"]}
    assert thread["lineText"] == "> Durable execution is overrated."
    assert response["repos"] == [str(repo)]
    file = repo / "pages/news.ycombinator.com/item-id-123.md"
    shown = json.loads(delta(repo, "show", "--workspace", "--json"))
    [t] = shown["threads"]
    assert t["path"] == "pages/news.ycombinator.com/item-id-123.md"
    assert t["line"] == line_of(file, "> Durable execution is overrated.")


def test_the_pages_threads_are_found_again_wherever_the_conversation_is(
    tmp_path: Path, repo: Path
) -> None:
    Host(tmp_path).handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("One."),
            "body": "?",
            "repo": str(repo),
        }
    )

    response = Host(tmp_path).handle({"type": "threads", "url": PAGE})

    assert [t["lineText"] for t in response["threads"]] == ["> One."]
    assert response["repos"] == [str(repo)]


def test_a_page_with_no_threads_has_none(tmp_path: Path) -> None:
    assert Host(tmp_path).handle({"type": "threads", "url": URL}) == {
        "site": "web",
        "files": [],
        "repos": [],
        "threads": [],
    }


def test_a_comment_on_a_page_with_no_conversation_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ThreadsError, match="first"):
        Host(tmp_path).handle(
            {
                "type": "comment",
                "url": URL,
                "anchor": anchor("One."),
                "body": "?",
                "repo": None,
            }
        )


def test_a_comment_into_a_directory_that_is_not_a_repo_is_refused(
    tmp_path: Path,
) -> None:
    with pytest.raises(ThreadsError, match="git"):
        Host(tmp_path).handle(
            {
                "type": "comment",
                "url": URL,
                "anchor": anchor("One."),
                "body": "?",
                "repo": str(tmp_path),
            }
        )


def test_a_link_added_to_the_conversation_is_found_there_from_anywhere(
    tmp_path: Path, repo: Path
) -> None:
    response = Host(tmp_path).handle({"type": "attach", "url": URL, "repo": str(repo)})

    assert response["repos"] == [str(repo)]
    assert (repo / "pages/news.ycombinator.com/item-id-123.md").is_file()
    again = Host(tmp_path).handle({"type": "threads", "url": PAGE})
    assert again == {
        "site": "web",
        "files": [str(repo / "pages/news.ycombinator.com/item-id-123.md")],
        "repos": [str(repo)],
        "threads": [],
    }


def test_a_link_added_twice_to_the_same_conversation_is_added_once(
    tmp_path: Path, repo: Path
) -> None:
    Host(tmp_path).handle({"type": "attach", "url": URL, "repo": str(repo)})
    response = Host(tmp_path).handle({"type": "attach", "url": PAGE, "repo": str(repo)})
    assert response["files"] == [
        str(repo / "pages/news.ycombinator.com/item-id-123.md")
    ]


def test_a_link_in_another_conversation_is_refused(tmp_path: Path, repo: Path) -> None:
    other = git_repo(tmp_path / "other")
    (other / "README.md").write_text("Another.\n")
    commit_all(other)
    Host(tmp_path).handle({"type": "attach", "url": URL, "repo": str(repo)})
    with pytest.raises(ThreadsError, match="conversation"):
        Host(tmp_path).handle({"type": "attach", "url": URL, "repo": str(other)})


def test_an_unpulled_github_issue_or_notion_page_can_be_commented_on_and_attached(
    tmp_path: Path, repo: Path
) -> None:
    host = Host(tmp_path)
    issue = "https://github.com/acme/log/issues/7"
    notion = "https://www.notion.so/acme/Draft-4138fc5677388094b495e58760a3112c"

    attached = host.handle({"type": "attach", "url": issue, "repo": str(repo)})
    assert attached["site"] == "web"
    assert (repo / "pages/github.com/acme-log-issues-7.md").is_file()

    commented = host.handle(
        {
            "type": "comment",
            "url": notion,
            "anchor": anchor("Draft paragraph."),
            "body": "Looks good?",
            "repo": str(repo),
        }
    )
    assert commented["site"] == "web"
    assert [t["lineText"] for t in commented["threads"]] == ["> Draft paragraph."]
    assert (
        repo / "pages/www.notion.so/acme-Draft-4138fc5677388094b495e58760a3112c.md"
    ).is_file()


def test_a_link_with_no_conversation_to_add_it_to_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ThreadsError, match="first"):
        Host(tmp_path).handle({"type": "attach", "url": URL, "repo": None})


def test_the_pages_in_conversations_are_listed_with_their_threads(
    tmp_path: Path, repo: Path
) -> None:
    """For marking links on a page to the pages in a conversation."""
    host = Host(tmp_path)
    host.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("One."),
            "body": "?",
            "repo": str(repo),
        }
    )
    host.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("Two."),
            "body": "?",
            "repo": str(repo),
        }
    )
    host.handle(
        {"type": "attach", "url": "https://example.com/post", "repo": str(repo)}
    )

    pages = host.handle({"type": "pages"})["pages"]

    assert sorted(pages, key=lambda p: p["url"]) == [
        {"url": "https://example.com/post", "repo": str(repo), "threads": 0},
        {"url": PAGE, "repo": str(repo), "threads": 2},
    ]
