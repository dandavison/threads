"""CLI commands: listen, progress, reply, show."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.test_store import anchor
from threads.store import Store


def run_cli(
    state_dir: Path, *args: str, input: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "threads.cli", *args],
        env={**os.environ, "THREADS_STATE_DIR": str(state_dir)},
        input=input,
        capture_output=True,
        text=True,
        check=False,
    )


def test_listen_progress_reply_and_show(tmp_path: Path) -> None:
    url = "https://github.com/dandavison/delta-maintenance/issues/26"
    store = Store(tmp_path)
    tid = store.comment(url, anchor("A bug in delta."), "What causes this?")

    listened = run_cli(tmp_path, "listen", url, "--agent", "claude")
    assert listened.returncode == 0
    assert f"New comment on thread {tid}" in listened.stdout
    assert f"Page: {url}" in listened.stdout
    assert "What causes this?" in listened.stdout

    prog = run_cli(
        tmp_path, "progress", tid, "--agent", "claude", input="Reading code."
    )
    assert prog.returncode == 0

    rep = run_cli(tmp_path, "reply", tid, "--agent", "claude", "Fixed by X.")
    assert rep.returncode == 0

    shown = run_cli(tmp_path, "show", url, "--json")
    assert shown.returncode == 0
    [thread] = json.loads(shown.stdout)["threads"]
    assert thread["id"] == tid
    assert thread["agent"] is None
    assert [c["body"] for c in thread["comments"]] == [
        "What causes this?",
        "Fixed by X.",
    ]


def test_reply_to_missing_thread_exits_with_error(tmp_path: Path) -> None:
    res = run_cli(tmp_path, "reply", "deadbeef", "hi")
    assert res.returncode == 1
    assert "error: No thread deadbeef" in res.stderr


def test_a_listener_is_told_of_a_comment_on_the_whole_page(tmp_path: Path) -> None:
    from tests.test_store import PAGE_ANCHOR

    url = "https://github.com/dandavison/delta-maintenance/issues/26"
    Store(tmp_path).comment(url, PAGE_ANCHOR, "What is this about?")
    printed = run_cli(tmp_path, "listen", url, "--agent", "bot").stdout
    assert "What is this about?" in printed
    assert "Quoted" not in printed and "Element" not in printed
