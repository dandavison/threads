"""Which agents are listening to a conversation's repo: delta's records of its
`threads listen` processes, as the side panel shows them."""

import fcntl
import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import IO

import pytest

from tests.test_browser import commit_all, git_repo
from threads import listeners
from threads.browser import Host


def record(repo: Path, stem: str, **fields: object) -> Path:
    directory = repo / ".git/delta/review/listeners"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{stem}.json").write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "head": "main",
                "agent": "claude",
                "started_at": "2026-12-21T17:14:12.435554Z",
                **fields,
            }
        )
    )
    lock = directory / f"{stem}.json.lock"
    lock.touch()
    return lock


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = git_repo(tmp_path / "conversation")
    subprocess.run(["git", "checkout", "-qb", "main"], cwd=repo, check=True)
    (repo / "README.md").write_text("A conversation.\n")
    commit_all(repo)
    return repo


@pytest.fixture
def held() -> Iterator[list[IO[str]]]:
    """Locks held as a running listener holds its record's."""
    files: list[IO[str]] = []
    yield files
    for f in files:
        f.close()


def hold(lock: Path, held: list[IO[str]]) -> None:
    f = lock.open("r+")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    held.append(f)


def test_a_listener_whose_lock_is_held_is_listening(
    repo: Path, held: list[IO[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    hold(record(repo, "1-a"), held)
    assert listeners.listening(repo) == [
        {
            "agent": "claude",
            "startedAt": "2026-12-21T17:14:12.435554Z",
            "pane": None,
        }
    ]


def test_a_listener_whose_lock_is_not_held_has_stopped(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    record(repo, "1-a")
    assert listeners.listening(repo) == []


def test_a_listener_on_another_branch_is_not_listening_to_the_conversation(
    repo: Path, held: list[IO[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    hold(record(repo, "1-a", head="other"), held)
    assert listeners.listening(repo) == []


def test_a_listener_is_in_the_tmux_pane_of_the_process_that_started_it(
    repo: Path, held: list[IO[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pane's process is an ancestor of the listener: here, of this test.
    monkeypatch.setattr(
        listeners,
        "panes",
        lambda: {os.getppid(): {"id": "%7", "session": "work", "window": "threads"}},
    )
    hold(record(repo, "1-a"), held)
    [listener] = listeners.listening(repo)
    assert listener["pane"] == {"id": "%7", "session": "work", "window": "threads"}


def test_the_native_host_says_who_is_listening_to_the_conversation(
    repo: Path, held: list[IO[str]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    hold(record(repo, "1-a", agent="antigravity"), held)
    response = Host(tmp_path).handle({"type": "listeners", "repo": str(repo)})
    assert [listener["agent"] for listener in response["listeners"]] == ["antigravity"]
