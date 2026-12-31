"""Send a comment to an agent's session with no agent listening, by delta.

The agents are those in delta's config (`agent` in git config's `[delta]` section). `delta tui
sessions` lists their sessions, and `delta tui send` sends a message to one where it is open, or
starts the agent to answer it, and prints what the agent says.
"""

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from threads.errors import ThreadsError, die
from threads.store import Store

NEW = "new"


def sessions() -> list[dict[str, Any]]:
    """A new session of each agent (`session` is `new`), then those they have."""
    try:
        done = subprocess.run(
            ["delta", "tui", "sessions"],
            capture_output=True,
            text=True,
            check=False,
            cwd=Path.home(),
        )
    except FileNotFoundError:
        return []
    if done.returncode != 0:
        die(f"Couldn't list sessions: {last_line(done.stderr) or 'delta failed'}")
    rows = [json.loads(line) for line in done.stdout.splitlines()]
    return [
        {
            "session": row["session"],
            "agent": row["agent"],
            "title": row.get("title"),
            "dir": row.get("dir"),
            "open": row.get("open", False),
        }
        for row in rows
        if "session" in row
    ]


def last_line(text: str) -> str:
    return next(reversed(text.strip().splitlines()), "").removeprefix("Error: ")


def worktrees() -> list[dict[str, str]]:
    """wormhole's projects, by name with their directories, the last visited first: none if
    wormhole isn't running."""
    port = os.environ.get("WORMHOLE_PORT", "7117")
    url = f"http://127.0.0.1:{port}/project/worktrees"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            found = json.load(response)
    except OSError:
        return []
    found.sort(key=lambda w: w.get("visited_at") or 0, reverse=True)
    return [{"name": w["project_key"], "dir": w["working_tree"]} for w in found]


def current_session() -> str | None:
    """The id of the agent session this process is run in, if it can be told."""
    try:
        done = subprocess.run(
            ["delta", "tui", "sessions", "--current"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def start(thread_id: str, cwd: str | None) -> None:
    """Have the thread's agent answer it, in a process that outlives this one: Chrome ends the
    native host when the side panel closes."""
    subprocess.Popen(
        [sys.executable, "-m", "threads.cli", "send", thread_id, "--cwd", cwd or ""],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def send(store: Store, thread_id: str, cwd: str | None) -> None:
    """Send the latest comments of the thread to its session, and post what the agent says in it.
    What goes wrong is shown in the thread."""
    thread = store.thread(thread_id)
    agent, session = thread["session"]["agent"], thread["session"]["id"]
    try:
        ask(store, thread, agent, session, cwd)
    except (ThreadsError, OSError) as e:
        store.fail(thread_id, str(e))


def ask(
    store: Store, thread: dict[str, Any], agent: str, session: str, cwd: str | None
) -> None:
    command = ["delta", "tui", "send", agent]
    if session != NEW:
        command += ["--session", session]
    with tempfile.TemporaryFile("w+") as stderr:
        try:
            delta = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                cwd=cwd if cwd and Path(cwd).is_dir() else Path.home(),
            )
        except FileNotFoundError:
            die(f"Couldn't ask {agent}: delta isn't installed")
        assert delta.stdin and delta.stdout
        with delta:
            try:
                delta.stdin.write(message(thread, agent))
                delta.stdin.close()
            except BrokenPipeError:
                pass  # It has exited, and says why on stderr.
            for line in delta.stdout:
                match json.loads(line):
                    case {"type": "session", "session": str(id)}:
                        store.set_session(thread["id"], agent, id)
                    case {"type": "progress", "body": str(body)}:
                        store.progress(thread["id"], body, agent)
                    case {"type": "reply", "body": str(body)}:
                        store.reply(thread["id"], body, agent)
                        return
                    case {"type": "failed", "body": str(why)}:
                        die(why)
        stderr.seek(0)
        die(last_line(stderr.read()) or f"Couldn't ask {agent}: delta failed")


def message(thread: dict[str, Any], agent: str) -> str:
    """What the agent is told: what the person would write in its session, open or not. It says
    what the thread is on and what is new in it, and nothing of threads or how to answer."""
    ctx = thread["context"]
    finished = [c for c in thread["comments"] if not c["unfinished"]]
    last = max((i for i, c in enumerate(finished) if c["agent"] == agent), default=-1)
    new = finished[last + 1 :]
    lines = [f"Comment on {thread['pageUrl']}"]
    # A comment on words selected in the part starts by quoting them, which may be the whole part.
    quoted = new and new[0]["body"].startswith(f"{thread['lineText']}\n")
    if thread["lineText"] and not quoted:
        lines += ["", thread["lineText"]]
    if image := ctx.get("image_path"):
        lines += ["", f"Image file: {image}"]
    for c in new:
        who = "" if c["agent"] is None else f"{c['agent']}: "
        lines += ["", f"{who}{c['body']}"]
    return "\n".join(lines)
