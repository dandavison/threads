"""Tracking running `threads listen` processes via flock."""

import fcntl
import json
import os
from pathlib import Path

import pytest

from threads import listeners
from threads.browser import Host

URL = "https://github.com/dandavison/delta-maintenance/issues/26"


def test_registered_listener_is_reported_and_cleaned_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    with listeners.register(tmp_path, URL, "claude", Path("/tmp/work")):
        found = listeners.listening(tmp_path, URL)
        assert len(found) == 1
        assert found[0]["agent"] == "claude"
        assert found[0]["url"] == URL
        assert found[0]["cwd"] == "/tmp/work"
        assert listeners.listening(tmp_path, "https://example.com/other") == []
    assert listeners.listening(tmp_path, URL) == []


def test_wildcard_listener_matches_any_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    with listeners.register(tmp_path, None, "antigravity", Path("/tmp/work")):
        response = Host(tmp_path).handle({"type": "listeners", "url": URL})
        assert [item["agent"] for item in response["listeners"]] == ["antigravity"]


def test_stale_unlocked_listener_record_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    directory = listeners.listeners_dir(tmp_path)
    (directory / "1-a.json").write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "agent": "claude",
                "url": URL,
                "cwd": "/tmp",
                "started_at": "2026-12-21T17:14:12Z",
            }
        )
    )
    (directory / "1-a.json.lock").touch()
    assert listeners.listening(tmp_path, URL) == []


def test_held_lock_keeps_listener_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listeners, "panes", dict)
    directory = listeners.listeners_dir(tmp_path)
    (directory / "1-a.json").write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "agent": "claude",
                "url": URL,
                "cwd": "/tmp",
                "started_at": "2026-12-21T17:14:12Z",
            }
        )
    )
    lock = directory / "1-a.json.lock"
    lock.touch()
    with lock.open("r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert [item["agent"] for item in listeners.listening(tmp_path, URL)] == [
            "claude"
        ]
