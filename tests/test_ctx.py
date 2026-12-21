"""GitHub issues fetched by ctx (`~/src/ctx`): a context repo holds one file per
post. threads reads them, so that the person can comment on an issue's page in
Chrome, and the agent with that context answers, but never pulls or pushes them."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.test_browser import commit_all, delta, git_repo
from threads import backend
from threads.browser import Host
from threads.ctx import CtxGitHubBackend
from threads.errors import ThreadsError

URL = "https://github.com/acme/log/issues/7"


def ctx_file(key: str, header: str, body: str) -> str:
    link = URL if key == "body" else f"{URL}#issuecomment-{key}"
    return f"""---
title: Notes
key: {"body" if key == "body" else repr(key)}
collection: issues/acme/log/7
provider: GitHub
truth: The body and comments of GitHub issue acme/log#7
id: {"body" if key == "body" else repr(key)}
link: {link}
time: 2026-12-20T11:31:21Z
updated: 2026-12-20T11:31:21Z
fetched: 2026-12-20T11:31:33.576Z
command: gh api --paginate --slurp repos/acme/log/issues/7/comments
by: ctx 0.1.0
---
### @{header} ({"issue body" if key == "body" else f"issuecomment-{key}"})

{body}
"""


def ctx_repo(root: Path, posts: dict[str, str]) -> dict[str, Path]:
    """A context repo with the issue's posts, by key, committed as `ctx fetch
    --commit` leaves them."""
    repo = git_repo(root)
    folder = repo / "issues/acme/log/7"
    folder.mkdir(parents=True)
    files = {}
    for key, body in posts.items():
        files[key] = folder / f"2026-12-20-{key}.md"
        files[key].write_text(ctx_file(key, "dan on 2026-12-20T11:31:21Z", body))
    commit_all(repo)
    return files


POSTS = {
    "body": "Intro paragraph.\n\n- item one\n- item two",
    "101": "# Entry\n\nFirst comment.",
}


def line_of(file: Path, line: str) -> int:
    return file.read_text().split("\n").index(line) + 1


def anchor(post: str, index: int, text: str) -> dict[str, object]:
    return {"post": post, "index": index, "text": text}


def test_a_ctx_file_is_known_by_its_link(tmp_path: Path) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b, url = backend.for_file(files["101"])
    assert isinstance(b, CtxGitHubBackend)
    assert url == f"{URL}#issuecomment-101"
    assert b.page_key(url) == b.page_key(URL)


def test_a_ctx_file_is_never_pulled_or_pushed(tmp_path: Path) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b, url = backend.for_file(files["101"])
    with pytest.raises(ThreadsError, match="ctx fetch"):
        b.pull(url, files["101"], True)
    with pytest.raises(ThreadsError, match="ctx"):
        b.push(files["101"], True, False)


def test_a_part_of_a_post_is_on_the_line_of_its_ctx_file_it_wrote(
    tmp_path: Path,
) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b = CtxGitHubBackend()
    assert b.line_of_anchor(
        files["101"], anchor("101", 1, "First comment.")
    ) == line_of(files["101"], "First comment.")
    assert b.line_of_anchor(files["body"], anchor("issue", 2, "item two")) == line_of(
        files["body"], "- item two"
    )


def test_a_line_of_a_ctx_file_is_on_the_part_of_the_post_that_wrote_it(
    tmp_path: Path,
) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b = CtxGitHubBackend()
    file = files["101"]
    file.write_text(file.read_text().replace("# Entry", "New.\n\n# Entry"))
    assert b.anchor_of_line(file, line_of(file, "First comment.")) == anchor(
        "101", 1, "First comment."
    )
    assert b.anchor_of_line(file, line_of(file, "New.")) is None
    header = "### @dan on 2026-12-20T11:31:21Z (issuecomment-101)"
    assert b.anchor_of_line(file, line_of(file, header)) is None


def test_a_line_edited_since_the_fetch_was_committed_is_on_no_part(
    tmp_path: Path,
) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b = CtxGitHubBackend()
    file = files["101"]
    file.write_text(file.read_text().replace("First comment.", "Edited."))
    assert b.anchor_of_line(file, line_of(file, "Edited.")) is None
    with pytest.raises(ThreadsError, match="edited since"):
        b.line_of_anchor(file, anchor("101", 1, "First comment."))


def test_a_part_changed_on_github_since_the_fetch_is_refused(tmp_path: Path) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    with pytest.raises(ThreadsError, match="changed on GitHub since"):
        CtxGitHubBackend().line_of_anchor(
            files["101"], anchor("101", 1, "Something else entirely now")
        )


def test_a_ctx_file_opens_its_post(tmp_path: Path) -> None:
    files = ctx_repo(tmp_path / "ctx", POSTS)
    b = CtxGitHubBackend()
    assert b.url_of_line(files["101"], line_of(files["101"], "First comment.")) == (
        f"{URL}#issuecomment-101"
    )


@pytest.fixture
def host(tmp_path: Path) -> tuple[Host, dict[str, Path]]:
    assert "--json" in delta(tmp_path, "show", "--help")
    return Host(tmp_path), ctx_repo(tmp_path / "ctx", POSTS)


def test_a_comment_on_an_issue_in_a_context_repo_is_a_thread_on_its_ctx_file(
    host: tuple[Host, dict[str, Path]],
) -> None:
    h, files = host
    a = anchor("101", 1, "First comment.")

    [thread] = h.handle({"type": "comment", "url": URL, "anchor": a, "body": "why?"})[
        "threads"
    ]

    assert thread["anchor"] == a
    assert thread["lineText"] == "First comment."
    shown = json.loads(delta(files["101"].parent, "show", "--workspace", "--json"))
    [t] = shown["threads"]
    assert t["path"] == "issues/acme/log/7/2026-12-20-101.md"
    assert t["line"] == line_of(files["101"], "First comment.")


def test_threads_on_every_post_of_the_issue_are_shown_and_answered(
    host: tuple[Host, dict[str, Path]],
) -> None:
    h, _ = host
    h.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("issue", 2, "item two"),
            "body": "a",
        }
    )
    h.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("101", 1, "First comment."),
            "body": "b",
        }
    )
    threads = h.handle({"type": "threads", "url": URL})["threads"]
    assert sorted(t["anchor"]["post"] for t in threads) == ["101", "issue"]

    [on_comment] = [t for t in threads if t["anchor"]["post"] == "101"]
    threads = h.handle(
        {"type": "reply", "url": URL, "threadId": on_comment["id"], "body": "and c"}
    )["threads"]
    [on_comment] = [t for t in threads if t["anchor"]["post"] == "101"]
    assert [c["body"] for c in on_comment["comments"]] == ["b", "and c"]


def test_a_post_the_context_repo_left_out_is_refused(
    host: tuple[Host, dict[str, Path]],
) -> None:
    h, _ = host
    with pytest.raises(ThreadsError, match="isn't in"):
        h.handle(
            {
                "type": "comment",
                "url": URL,
                "anchor": anchor("999", 0, "x"),
                "body": "?",
            }
        )
    with pytest.raises(ThreadsError, match="title"):
        h.handle(
            {
                "type": "comment",
                "url": URL,
                "anchor": anchor("title", 0, "Notes"),
                "body": "?",
            }
        )


def test_a_post_in_two_context_repos_is_refused(tmp_path: Path) -> None:
    ctx_repo(tmp_path / "one", POSTS)
    ctx_repo(tmp_path / "two", {"101": POSTS["101"]})
    with pytest.raises(ThreadsError, match="2026-12-20-101.md"):
        Host(tmp_path).handle({"type": "threads", "url": URL})


def test_an_issue_both_pulled_and_in_a_context_repo_is_refused(tmp_path: Path) -> None:
    from tests.test_github import ISSUE, FakeGitHub
    from threads.github.backend import GitHubBackend

    ctx_repo(tmp_path / "ctx", POSTS)
    pulled = git_repo(tmp_path / "pulled") / "issue.md"
    GitHubBackend(FakeGitHub(ISSUE)).pull(URL, pulled, True)
    commit_all(pulled.parent)
    with pytest.raises(ThreadsError, match="issue.md"):
        Host(tmp_path).handle({"type": "threads", "url": URL})


def test_delta_finds_the_ctx_files_repo_from_any_directory(
    host: tuple[Host, dict[str, Path]],
) -> None:
    """The threads are delta's workspace threads of the context repo, as the agent
    with that context reads them by listening there."""
    h, files = host
    h.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("101", 1, "First comment."),
            "body": "?",
        }
    )
    listened = subprocess.run(
        ["delta", "tui", "threads", "listen", "--workspace"],
        cwd=files["101"].parent.parent,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
    assert "Please respond to this thread" in listened
