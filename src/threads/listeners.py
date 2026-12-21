"""Which agents are listening to a conversation: running `delta tui threads listen`
in its repo, which delivers the comments sent from the side panel to them.

delta records each running listener under `<git common dir>/delta/review/listeners/`
(`Listener` in delta-tui's `src/pr/local.rs`): a JSON record, and a lock file that
the listener holds while it runs. A record whose lock isn't held is of a listener
that stopped. delta doesn't publish these records as an interface, so a change to
them in delta-tui breaks this.

A listener's session is found from its process: the tmux pane whose process is an
ancestor of it, which is the pane of the agent that started it.
"""

import fcntl
import json
import subprocess
from pathlib import Path
from typing import Any

from threads import files
from threads.errors import die


def listening(repo: Path) -> list[dict[str, Any]]:
    """The agents listening to the workspace threads of `repo`'s branch."""
    root, _ = files.worktree(repo / "-")
    common = Path(git(root, "rev-parse", "--git-common-dir"))
    branch = git(root, "branch", "--show-current")
    directory = (root / common).resolve() / "delta" / "review" / "listeners"
    found = []
    tmux = None
    for record in sorted(directory.glob("*.json")):
        if not held(record.with_suffix(".json.lock")):
            continue
        try:
            listener = json.loads(record.read_text())
        except (OSError, json.JSONDecodeError):
            # Gone, or being written, since it was listed.
            continue
        if listener.get("head") != branch:
            continue
        if tmux is None:
            tmux = panes()
        found.append(
            {
                "agent": listener.get("agent"),
                "startedAt": listener.get("started_at"),
                "pane": pane_of(int(listener["pid"]), tmux),
            }
        )
    return found


def held(lock: Path) -> bool:
    """Whether a listener holds its lock file: it does while it runs."""
    try:
        with lock.open("r") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
    except FileNotFoundError:
        return False


def panes() -> dict[int, dict[str, str]]:
    """Each tmux pane, by the pid of its process; none if tmux isn't running."""
    try:
        done = subprocess.run(
            [
                "tmux",
                "list-panes",
                "-a",
                "-F",
                "#{pane_pid}\t#{pane_id}\t#{session_name}\t#{window_name}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return {}
    found = {}
    for line in done.stdout.splitlines() if done.returncode == 0 else []:
        pid, pane, session, window = line.split("\t", 3)
        found[int(pid)] = {"id": pane, "session": session, "window": window}
    return found


def pane_of(pid: int, tmux: dict[int, dict[str, str]]) -> dict[str, str] | None:
    """The tmux pane whose process is `pid` or an ancestor of it."""
    while pid > 1:
        if pid in tmux:
            return tmux[pid]
        done = subprocess.run(
            ["ps", "-o", "ppid=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0 or not done.stdout.strip():
            return None
        pid = int(done.stdout.strip())
    return None


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        die(f"Couldn't read {root}'s git repo: {done.stderr.strip()}")
    return done.stdout.strip()
