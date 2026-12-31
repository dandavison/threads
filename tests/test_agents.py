"""Sending a thread to an agent's session, with an agent that is `fake_agent.py`."""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.test_store import URL, anchor
from threads import agents, listeners
from threads.store import Store, page_key

FAKE = Path(__file__).with_name("fake_agent.py")


@pytest.fixture
def sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], list[Any]]:
    """What the agent `bot`, in a git config of the test's, was sent."""
    log = tmp_path / "log"
    config = tmp_path / "gitconfig"
    config.write_text(f"[delta]\n\tagent = bot '{sys.executable}' '{FAKE}'\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


def ask(store: Store, session: str, agent: str = "bot") -> str:
    thread_id = store.comment(URL, anchor("One."), "Is it right?")
    store.give(thread_id, agent, session)
    agents.send(store, thread_id, None)
    return thread_id


def prompt(sent: list[Any]) -> str:
    [asked] = [m for m in sent if m.get("method") == "session/prompt"]
    return asked["params"]["prompt"][0]["text"]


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
    for told in ("Is it right?", "> One.", page_key(URL), "Answer directly"):
        assert told in text
    assert store.claim_next() is None


def test_an_open_session_is_told_only_what_the_person_would_type(
    tmp_path: Path, sent: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE", "open")
    store = Store(tmp_path)
    ask(store, "abc")
    assert (
        prompt(sent())
        == f"Comment on {store.all_threads()[0]['pageUrl']}\n\n> One.\n\nIs it right?"
    )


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
    ("does", "agent", "why"),
    [
        (
            "refuse",
            "bot",
            "Couldn't ask bot: its session is waiting for you. Answer it there",
        ),
        ("crash", "bot", "Couldn't ask bot: fake-agent isn't installed"),
        ("", "other", "Couldn't ask other: other isn't an agent in delta's config"),
    ],
)
def test_the_thread_says_why_it_could_not_be_answered(
    tmp_path: Path,
    sent: Any,
    monkeypatch: pytest.MonkeyPatch,
    does: str,
    agent: str,
    why: str,
) -> None:
    monkeypatch.setenv("FAKE", does)
    store = Store(tmp_path)
    thread_id = ask(store, "abc", agent)
    failed = store.thread(thread_id)["agent"]
    assert failed is not None and (failed["state"], failed["error"]) == ("failed", why)
    assert bodies(store, thread_id) == [(None, "Is it right?")]
    # Another message, which does go through, is not held up by it.
    monkeypatch.setenv("FAKE", "")
    store.user_reply(thread_id, "Again?")
    store.give(thread_id, "bot", "abc")
    agents.send(store, thread_id, None)
    assert store.thread(thread_id)["agent"] is None


def test_permission_is_refused_and_the_reply_says_so(
    tmp_path: Path, sent: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE", "ask")
    store = Store(tmp_path)
    thread_id = ask(store, "abc")
    assert bodies(store, thread_id)[-1][1] == (
        "It is **fine**.\n\n(Permission refused: rm x)"
    )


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
    [new] = [m for m in sent() if m.get("method") == "session/new"]
    assert new["params"]["cwd"] == str(tree)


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
