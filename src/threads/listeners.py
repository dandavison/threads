"""Track agents running `threads listen` using advisory flock lock files.

Each running listener writes `<state_dir>/listeners/<pid>-<rand>.json` and holds an
exclusive flock on the sibling `.json.lock` file while alive. If the process dies,
the OS releases the lock and stale records are ignored and cleaned up.
"""

import fcntl
import json
import os
import secrets
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from threads.store import now_iso, page_key


def listeners_dir(state_dir: Path) -> Path:
    directory = state_dir / "listeners"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@contextmanager
def register(
    state_dir: Path,
    url: str | None,
    agent: str | None,
    cwd: Path,
    session: str | None = None,
) -> Generator[None]:
    """Register the current process as listening for comments on `url` (or any page)."""
    directory = listeners_dir(state_dir)
    stem = f"{os.getpid()}-{secrets.token_hex(4)}"
    record = directory / f"{stem}.json"
    lock = directory / f"{stem}.json.lock"
    key = page_key(url) if url is not None else None
    lock_file = lock.open("w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "agent": agent,
                    "url": key,
                    "cwd": str(cwd),
                    "session": session,
                    "started_at": now_iso(),
                }
            )
            + "\n"
        )
        yield
    finally:
        for path in (record, lock):
            try:
                path.unlink()
            except OSError:
                pass
        lock_file.close()


def listening(state_dir: Path, url: str | None = None) -> list[dict[str, Any]]:
    """The agents currently listening to `url` (or to all pages)."""
    directory = state_dir / "listeners"
    if not directory.is_dir():
        return []
    key = page_key(url) if url is not None else None
    found = []
    tmux = None
    for record in sorted(directory.glob("*.json")):
        lock = record.with_suffix(".json.lock")
        if not held(lock):
            continue
        try:
            listener = json.loads(record.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        target = listener.get("url")
        if key is not None and target is not None and target != key:
            continue
        if tmux is None:
            tmux = panes()
        found.append(
            {
                "agent": listener.get("agent"),
                "url": target,
                "cwd": listener.get("cwd"),
                "session": listener.get("session"),
                "startedAt": listener.get("started_at"),
                "pane": pane_of(int(listener["pid"]), tmux),
            }
        )
    return found


def held(lock: Path) -> bool:
    """Whether a listener holds its lock file."""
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
    """Each tmux pane, by the pid of its process; empty if tmux isn't running."""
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
    except OSError:
        return {}
    found = {}
    for line in done.stdout.splitlines() if done.returncode == 0 else []:
        pid, pane, session, window = line.split("\t", 3)
        found[int(pid)] = {"id": pane, "session": session, "window": window}
    return found


def pane_of(pid: int, tmux: dict[int, dict[str, str]]) -> dict[str, str] | None:
    """The tmux pane whose process is `pid` or an ancestor of it."""
    if not tmux:
        return None
    while pid > 1:
        if pid in tmux:
            return tmux[pid]
        try:
            done = subprocess.run(
                ["ps", "-o", "ppid=", "-p", str(pid)],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            return None
        if done.returncode != 0 or not done.stdout.strip():
            return None
        pid = int(done.stdout.strip())
    return None
