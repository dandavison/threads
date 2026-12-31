"""Sending a thread to an agent's session, with a delta that is `fake_delta.py`."""

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.test_store import URL, anchor
from threads import agents, listeners
from threads.store import Store, page_key

FAKE = Path(__file__).with_name("fake_delta.py")


@pytest.fixture
def sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], list[Any]]:
    """What delta was given to send."""
    log = tmp_path / "log"
    bin = tmp_path / "bin"
    bin.mkdir()
    delta = bin / "delta"
    delta.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{FAKE}' \"$@\"\n")
    delta.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(log))
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


def ask(store: Store, session: str, agent: str = "bot") -> str:
    thread_id = store.comment(URL, anchor("One."), "Is it right?")
    store.give(thread_id, agent, session)
    agents.send(store, thread_id, None)
    return thread_id


def prompt(sent: list[Any]) -> str:
    [asked] = sent
    return asked["message"]


def bodies(store: Store, thread_id: str) -> list[tuple[str | None, str]]:
    return [(c["agent"], c["body"]) for c in store.thread(thread_id)["comments"]]


def test_a_new_session_answers_and_is_the_threads(tmp_path: Path, sent: Any) -> None:
    store = Store(tmp_path)
    thread_id = ask(store, "new")
    assert bodies(store, thread_id) == [
        (None, "Is it right?"),
        ("bot", "It is **fine**."),
    ]
    thread = store.thread(thread_id)
    assert thread["session"] == {"id": "made", "agent": "bot"}
    assert thread["agent"] is None
    text = prompt(sent())
    assert text == f"Comment on {page_key(URL)}\n\n> One.\n\nIs it right?"
    assert store.claim_next() is None


def test_a_later_message_says_only_what_is_new(tmp_path: Path, sent: Any) -> None:
    store = Store(tmp_path)
    thread_id = ask(store, "abc")
    (tmp_path / "log").unlink()
    store.user_reply(thread_id, "And now?")
    store.give(thread_id, "bot", "abc")
    agents.send(store, thread_id, None)
    text = prompt(sent())
    assert "And now?" in text
    assert "Is it right?" not in text and "fine" not in text


@pytest.mark.parametrize(
    ("fails", "agent", "why"),
    [
        ("Couldn't ask bot: do this", "bot", "Couldn't ask bot: do this"),
        ("", "x", "Couldn't ask x: it isn't an agent in delta's config"),
    ],
)
def test_the_thread_says_why_it_could_not_be_answered(
    tmp_path: Path,
    sent: Any,
    monkeypatch: pytest.MonkeyPatch,
    fails: str,
    agent: str,
    why: str,
) -> None:
    monkeypatch.setenv("FAKE_FAILS", fails)
    store = Store(tmp_path)
    thread_id = ask(store, "abc", agent)
    failed = store.thread(thread_id)["agent"]
    assert failed is not None and (failed["state"], failed["error"]) == ("failed", why)
    assert bodies(store, thread_id) == [(None, "Is it right?")]
    # Another message, which does go through, is not held up by it.
    monkeypatch.setenv("FAKE_FAILS", "")
    store.user_reply(thread_id, "Again?")
    store.give(thread_id, "bot", "abc")
    agents.send(store, thread_id, None)
    assert store.thread(thread_id)["agent"] is None


def test_a_thread_says_which_session_took_it_by_listening(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.comment(URL, anchor("One."), "Is it right?")
    with listeners.register(store.state_dir, None, "bot", tmp_path, "abc"):
        [listener] = listeners.listening(store.state_dir)
        assert listener["session"] == "abc"
    taken = store.claim_next(agent="bot", session="abc")
    assert taken is not None
    assert taken["session"] == {"id": "abc", "agent": None}


def test_a_database_made_before_sessions_is_still_read(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.comment(URL, anchor("One."), "Is it right?")
    with store._connect() as conn:
        for table, column in (
            ("threads", "session_id"),
            ("threads", "session_agent"),
            ("messages", "error"),
        ):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    [thread] = Store(tmp_path).all_threads()
    assert thread["session"] is None


def test_a_session_works_in_the_directory_it_is_given(
    tmp_path: Path, sent: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path)
    tree = tmp_path / "tree"
    tree.mkdir()
    thread_id = store.comment(URL, anchor("One."), "Is it right?")
    store.give(thread_id, "bot", "new")
    agents.send(store, thread_id, str(tree))
    [new] = sent()
    assert new["session"] is None
    assert Path(new["cwd"]).resolve() == tree.resolve()


def test_no_worktrees_are_listed_without_wormhole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WORMHOLE_PORT", "1")
    assert agents.worktrees() == []


def test_a_comment_an_agent_has_taken_is_not_given_to_another(tmp_path: Path) -> None:
    store = Store(tmp_path)
    thread_id = store.comment(URL, anchor("One."), "Is it right?")
    store.claim_next(agent="bot", session="listener")
    assert not store.give(thread_id, "other", "abc")
    assert store.thread(thread_id)["session"] == {"id": "listener", "agent": None}


def test_an_agent_is_told_of_a_comment_on_the_whole_page(
    tmp_path: Path, sent: Any
) -> None:
    from tests.test_store import PAGE_ANCHOR

    store = Store(tmp_path)
    thread_id = store.comment(URL, PAGE_ANCHOR, "What is this about?")
    store.give(thread_id, "bot", "abc")
    agents.send(store, thread_id, None)
    assert prompt(sent()) == f"Comment on {page_key(URL)}\n\nWhat is this about?"
    assert bodies(store, thread_id)[-1] == ("bot", "It is **fine**.")


def test_words_selected_on_the_page_are_quoted_once(tmp_path: Path, sent: Any) -> None:
    store = Store(tmp_path)
    thread_id = store.comment(URL, anchor("delta"), "> delta\n\nIs there a precedent?")
    store.give(thread_id, "bot", "abc")
    agents.send(store, thread_id, None)
    assert (
        prompt(sent())
        == f"Comment on {page_key(URL)}\n\n> delta\n\nIs there a precedent?"
    )
