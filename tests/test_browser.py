"""The native messaging host that lets the threads Chrome extension show a pulled
page's delta threads beside its blocks in Notion, and start and answer them."""

import io
import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.pages import build
from tests.test_plan import PAGE
from threads import files
from threads.browser import Host, agent_state, find_pulled_file, serve
from threads.errors import ThreadsError
from threads.native_messaging import read_message, write_message
from threads.notion import sync
from threads.notion.api import page_url
from threads.notion.backend import block_of_line, line_of_block
from threads.notion.parse import mark_read_only
from threads.notion.render import Document, render


def pulled() -> tuple[Document, dict[str, str]]:
    built = build("Title", PAGE)
    doc = render(built.tree(), page_url(built.page_id))
    mark_read_only(doc)
    return doc, built.ids


def line_of(text: str, line: str) -> int:
    return text.split("\n").index(line) + 1


def test_a_block_is_on_the_line_it_wrote() -> None:
    doc, ids = pulled()
    text = doc.markdown()
    assert line_of_block(doc, text, ids["Gamma."]) == line_of(text, "Gamma.")


def test_a_block_moved_by_edits_above_it_is_on_its_new_line() -> None:
    doc, ids = pulled()
    text = doc.markdown().replace("Gamma.", "New.\n\nGamma.")
    assert line_of_block(doc, text, ids["Gamma."]) == line_of(text, "Gamma.")


def test_a_nested_block_is_on_its_own_line() -> None:
    doc, ids = pulled()
    text = doc.markdown()
    assert line_of_block(doc, text, ids["nested"]) == line_of(text, "  - nested")


def test_the_page_is_on_its_title_line() -> None:
    doc, _ = pulled()
    text = doc.markdown()
    assert line_of_block(doc, text, doc.page_id) == line_of(text, "# Title")


def test_a_block_edited_since_the_pull_is_refused() -> None:
    doc, ids = pulled()
    text = doc.markdown().replace("Gamma.", "Gamma, edited.")
    with pytest.raises(ThreadsError, match="edited since"):
        line_of_block(doc, text, ids["Gamma."])


def test_a_block_not_in_the_pull_is_refused() -> None:
    doc, _ = pulled()
    with pytest.raises(ThreadsError, match="pull"):
        line_of_block(doc, doc.markdown(), "00000000-0000-0000-0000-000000000000")


def test_a_line_is_on_the_block_that_wrote_it() -> None:
    doc, ids = pulled()
    text = doc.markdown().replace("Gamma.", "New.\n\nGamma.")
    assert block_of_line(doc, text, line_of(text, "Gamma.")) == ids["Gamma."]
    assert block_of_line(doc, text, line_of(text, "  - nested")) == ids["nested"]
    assert block_of_line(doc, text, line_of(text, "# Title")) == doc.page_id


def test_a_line_edited_since_the_pull_is_on_no_block() -> None:
    doc, _ = pulled()
    text = doc.markdown().replace("Gamma.", "Gamma, edited.")
    assert block_of_line(doc, text, line_of(text, "Gamma, edited.")) is None


def git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    return path


def commit_all(repo: Path) -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
        cwd=repo,
        check=True,
    )


def write_pulled(file: Path, doc: Document) -> None:
    sync.write(file, doc)
    commit_all(files.worktree(file)[0])


def test_the_pulled_file_is_found_by_the_page_id_in_its_url(tmp_path: Path) -> None:
    doc, _ = pulled()
    file = git_repo(tmp_path / "repo") / "docs" / "page.md"
    file.parent.mkdir()
    write_pulled(file, doc)
    other = git_repo(tmp_path / "other") / "notes.md"
    other.write_text(f"Notes linking to {doc.url}\n")

    plain = doc.page_id.replace("-", "")
    url = f"https://www.notion.so/workspace/Some-Title-{plain}?pvs=4#abc"
    assert find_pulled_file(url, tmp_path)[1] == [file]


def test_unpulled_notion_page_falls_back_to_web_page(tmp_path: Path) -> None:
    from threads.web import WebPageBackend

    doc, _ = pulled()
    git_repo(tmp_path / "repo")
    b, page_files = find_pulled_file(doc.url, tmp_path)
    assert isinstance(b, WebPageBackend)
    assert page_files == []


def test_two_pulled_files_are_refused(tmp_path: Path) -> None:
    doc, _ = pulled()
    for name in ("a", "b"):
        write_pulled(git_repo(tmp_path / name) / "page.md", doc)
    with pytest.raises(ThreadsError, match="2 files"):
        find_pulled_file(doc.url, tmp_path)


def test_a_page_that_threads_does_not_work_on_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ThreadsError, match="web pages"):
        find_pulled_file("file:///tmp/notes.html", tmp_path)


def delta(repo: Path, *args: str, input: str = "") -> str:
    return subprocess.run(
        ["delta", "tui", "threads", *args],
        cwd=repo,
        input=input,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.fixture
def page(tmp_path: Path) -> tuple[Host, Document, dict[str, str], Path]:
    help = delta(tmp_path, "show", "--help")
    assert "--json" in help, "needs a delta with `delta tui threads show --json`"
    doc, ids = pulled()
    file = git_repo(tmp_path / "repo") / "page.md"
    write_pulled(file, doc)
    return Host(tmp_path), doc, ids, file


def test_a_comment_on_a_block_starts_a_thread_on_its_line_and_messages_an_agent(
    page: tuple[Host, Document, dict[str, str], Path],
) -> None:
    host, doc, ids, file = page
    response = host.handle(
        {
            "type": "comment",
            "url": doc.url,
            "anchor": {"blockId": ids["Gamma."]},
            "body": "louder",
        }
    )

    [thread] = response["threads"]
    assert thread["anchor"] == {"blockId": ids["Gamma."]}
    assert thread["lineText"] == "Gamma."
    assert [(c["agent"], c["body"]) for c in thread["comments"]] == [(None, "louder")]
    shown = json.loads(delta(file.parent, "show", "--workspace", "--json"))
    assert shown["threads"][0]["line"] == line_of(file.read_text(), "Gamma.")
    listened = subprocess.run(
        ["delta", "tui", "threads", "listen", "--workspace"],
        cwd=file.parent,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
    assert f"about thread {thread['id']}" in listened
    assert "Please respond to this thread" in listened


def test_a_reply_and_an_agents_progress_show_in_the_thread(
    page: tuple[Host, Document, dict[str, str], Path],
) -> None:
    host, doc, ids, file = page
    [thread] = host.handle(
        {
            "type": "comment",
            "url": doc.url,
            "anchor": {"blockId": ids["Gamma."]},
            "body": "louder",
        }
    )["threads"]
    delta(
        file.parent,
        *("progress", thread["id"], "--workspace", "--agent", "bot"),
        input="Looking.",
    )

    response = host.handle(
        {"type": "reply", "url": doc.url, "threadId": thread["id"], "body": "and now"}
    )

    [thread] = response["threads"]
    comments = [(c["agent"], c["body"], c["unfinished"]) for c in thread["comments"]]
    assert (None, "and now", False) in comments
    assert ("bot", "Looking.", True) in comments


def test_a_thread_follows_its_block_and_is_on_none_once_the_line_is_edited(
    page: tuple[Host, Document, dict[str, str], Path],
) -> None:
    host, doc, ids, file = page
    host.handle(
        {
            "type": "comment",
            "url": doc.url,
            "anchor": {"blockId": ids["Gamma."]},
            "body": "louder",
        }
    )

    file.write_text(file.read_text().replace("Gamma.", "New.\n\nGamma."))
    [thread] = host.handle({"type": "threads", "url": doc.url})["threads"]
    assert thread["anchor"] == {"blockId": ids["Gamma."]}

    file.write_text(file.read_text().replace("Gamma.", "Gamma, edited."))
    [thread] = host.handle({"type": "threads", "url": doc.url})["threads"]
    assert thread["anchor"] is None


def test_the_host_answers_each_message_and_returns_errors(tmp_path: Path) -> None:
    stdin = io.BytesIO()
    write_message(stdin, {"type": "bogus"})
    write_message(stdin, {"type": "threads", "url": "file:///tmp/notes.html"})
    stdin.seek(0)
    stdout = io.BytesIO()

    serve(Host(tmp_path), stdin, stdout)

    stdout.seek(0)
    responses = [read_message(stdout), read_message(stdout)]
    assert read_message(stdout) is None
    for r in responses:
        assert isinstance(r, dict) and "error" in r


def test_a_comment_on_a_github_issue_is_on_the_line_of_the_part_clicked(
    tmp_path: Path,
) -> None:
    from tests.test_github import ISSUE, URL, FakeGitHub
    from threads.github.backend import GitHubBackend

    assert "--json" in delta(tmp_path, "show", "--help")
    file = git_repo(tmp_path / "repo") / "issue.md"
    GitHubBackend(FakeGitHub(ISSUE)).pull(URL, file, True)
    commit_all(file.parent)
    host = Host(tmp_path)
    anchor = {"post": "101", "index": 1, "text": "First comment."}

    [thread] = host.handle(
        {
            "type": "comment",
            "url": f"{URL}#issuecomment-101",
            "anchor": anchor,
            "body": "?",
        }
    )["threads"]

    assert thread["anchor"] == anchor
    assert thread["lineText"] == "First comment."


def test_a_thread_says_what_an_agent_is_doing_about_it(
    page: tuple[Host, Document, dict[str, str], Path],
) -> None:
    host, doc, ids, file = page

    def agent() -> object:
        [thread] = host.handle({"type": "threads", "url": doc.url})["threads"]
        return thread["agent"]

    [thread] = host.handle(
        {
            "type": "comment",
            "url": doc.url,
            "anchor": {"blockId": ids["Gamma."]},
            "body": "?",
        }
    )["threads"]
    assert agent() == {"state": "waiting", "since": thread["agent"]["since"]}

    subprocess.run(
        ["delta", "tui", "threads", "listen", "--workspace"],
        cwd=file.parent,
        capture_output=True,
        timeout=10,
        check=True,
    )
    working = agent()
    assert isinstance(working, dict)
    assert working["state"] == "working"
    assert working["progress"] is None

    delta(
        file.parent,
        *("progress", thread["id"], "--workspace", "--agent", "bot"),
        input="Looking.",
    )
    working = agent()
    assert isinstance(working, dict)
    assert (working["state"], working["progress"]) == ("working", "Looking.")

    delta(
        file.parent,
        "reply",
        thread["id"],
        "--workspace",
        "--agent",
        "bot",
        input="Done.",
    )
    assert agent() is None


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def test_an_agent_that_shows_no_sign_of_work_for_ten_minutes_is_silent() -> None:
    since = (NOW - timedelta(minutes=30)).isoformat()
    active = (NOW - timedelta(minutes=11)).isoformat()
    delta_agent = {
        "state": "working",
        "since": since,
        "active": active,
        "progress": "x",
    }
    assert agent_state(delta_agent, NOW) == {"state": "silent", "since": active}


def test_an_agent_that_showed_work_in_the_last_ten_minutes_is_working() -> None:
    since = (NOW - timedelta(minutes=30)).isoformat()
    active = (NOW - timedelta(minutes=9)).isoformat()
    delta_agent = {
        "state": "working",
        "since": since,
        "active": active,
        "progress": "x",
    }
    assert agent_state(delta_agent, NOW) == {
        "state": "working",
        "since": since,
        "progress": "x",
    }


def test_a_message_no_agent_was_given_is_waiting_however_long_ago() -> None:
    since = (NOW - timedelta(hours=3)).isoformat()
    assert agent_state({"state": "waiting", "since": since}, NOW) == {
        "state": "waiting",
        "since": since,
    }
    assert agent_state(None, NOW) is None
