"""Send a comment to an agent's session, over the Agent Client Protocol (ACP), with no agent
listening.

The agents are those delta tui is configured with (`agent` in git config's `[delta]` section),
whose commands speak ACP on stdio. With `delta tui acp`, a session that is open in a terminal is
sent the message there. `delta tui sessions` lists their sessions.
"""

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from threads.errors import ThreadsError, die
from threads.store import Store

NEW = "new"
# In the answer to resuming a session: it is open in a terminal, which shows a message as the
# person's own words.
OPEN = "delta-tui/open"
PROGRESS_SECONDS = 0.5
RESPOND = """
Answer directly in your response: it is posted as your reply in the thread. Do not run \
`threads reply` or `threads progress`."""


def commands() -> dict[str, str]:
    """The shell command of each agent, by its name."""
    done = subprocess.run(
        ["git", "config", "--global", "--includes", "--get-all", "delta.agent"],
        capture_output=True,
        text=True,
        check=False,
    )
    pairs = (line.split(None, 1) for line in done.stdout.splitlines())
    return {pair[0]: pair[1] for pair in pairs if len(pair) == 2}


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
        said = done.stderr.strip().splitlines()
        die(f"Couldn't list sessions: {said[-1] if said else 'delta failed'}")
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
    directory = Path(cwd) if cwd and Path(cwd).is_dir() else Path.home()
    try:
        command = commands().get(agent)
        if command is None:
            die(f"{agent} isn't an agent in delta's config")
        reply = Turn(store, thread, agent, command, directory).take(session)
    except (ThreadsError, OSError) as e:
        store.fail(thread_id, f"Couldn't ask {agent}: {e}")
        return
    store.reply(thread_id, reply, agent)


class Said:
    """What an agent has said in a turn: its last message, since the last tool it called."""

    def __init__(self) -> None:
        self.message = ""
        self.id: str | None = None
        self.tool: str | None = None

    def take(self, update: dict[str, Any]) -> None:
        match update.get("sessionUpdate"):
            case "agent_message_chunk":
                text = (update.get("content") or {}).get("text")
                if not isinstance(text, str):
                    return
                if self.tool is not None or update.get("messageId") != self.id:
                    self.message = ""
                self.id, self.tool = update.get("messageId"), None
                self.message += text
            case "tool_call":
                self.tool = str(update.get("title") or "Using a tool")

    def progress(self) -> str:
        return "\n\n".join(filter(None, [self.message, self.tool and f"*{self.tool}*"]))


class Turn:
    """One turn of an agent, in a process of its own."""

    def __init__(
        self,
        store: Store,
        thread: dict[str, Any],
        agent: str,
        command: str,
        directory: Path,
    ) -> None:
        self.store, self.thread, self.agent = store, thread, agent
        self.directory = directory
        self.requests = 0
        self.refused: list[str] = []
        self.stderr = tempfile.TemporaryFile("w+")  # noqa: SIM115
        self.process = subprocess.Popen(
            ["sh", "-c", command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr,
            text=True,
            cwd=directory,
        )

    def take(self, session: str) -> str:
        """The agent's reply to the thread's latest comments, in `session`, or a new one."""
        held = None
        try:
            can = self.request(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {},
                    "clientInfo": {"name": "threads", "version": "0"},
                },
            ).get("agentCapabilities", {})
            place: dict[str, Any] = {"cwd": str(self.directory), "mcpServers": []}
            is_open = False
            if session == NEW:
                session = self.request("session/new", place)["sessionId"]
                self.store.set_session(self.thread["id"], self.agent, session)
            else:
                resumes = "resume" in can.get("sessionCapabilities", {})
                held = hold(session)
                resumed = self.request(
                    "session/resume" if resumes else "session/load",
                    {**place, "sessionId": session},
                )
                is_open = (resumed.get("_meta") or {}).get(OPEN) is True
                if is_open:
                    held.close()  # It takes messages when it can.
            said = Said()
            shown = ["", 0.0]

            def on_update(update: dict[str, Any]) -> None:
                said.take(update)
                body = said.progress()
                now = time.monotonic()
                if (
                    body
                    and body != shown[0]
                    and now - float(shown[1]) >= PROGRESS_SECONDS
                ):
                    self.store.progress(self.thread["id"], body, self.agent)
                    shown[:] = [body, now]

            text = message(self.thread, self.agent, typed=is_open)
            ended = self.request(
                "session/prompt",
                {"sessionId": session, "prompt": [{"type": "text", "text": text}]},
                on_update,
            )
            notes = [f"(Permission refused: {what})" for what in self.refused]
            if (reason := ended.get("stopReason", "end_turn")) != "end_turn":
                notes.insert(0, f"(Stopped early: {reason})")
            reply = "\n\n".join(filter(None, [said.message, *notes]))
            return reply or die("it ended without an answer")
        finally:
            assert self.process.stdin
            self.process.stdin.close()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            if held is not None:
                held.close()

    def write(self, body: dict[str, Any]) -> None:
        assert self.process.stdin
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **body}) + "\n")
            self.process.stdin.flush()
        except BrokenPipeError:
            self.exited()

    def exited(self) -> None:
        self.process.wait()
        self.stderr.seek(0)
        said = self.stderr.read().strip().splitlines()
        die(said[-1].removeprefix("Error: ") if said else "it exited without answering")

    def request(
        self,
        method: str,
        params: dict[str, Any],
        on_update: Callable[[dict[str, Any]], None] = lambda _: None,
    ) -> dict[str, Any]:
        self.requests += 1
        number = self.requests
        self.write({"id": number, "method": method, "params": params})
        assert self.process.stdout
        for line in self.process.stdout:
            try:
                got = json.loads(line)
            except json.JSONDecodeError:
                continue
            asked = got.get("method")
            if asked == "session/update":
                on_update(got["params"]["update"])
            elif asked and "id" in got:
                self.answer(asked, got)
            elif not asked and got.get("id") == number:
                if error := got.get("error"):
                    die(str(error.get("message") or "unknown error"))
                return got.get("result") or {}
        self.exited()
        raise AssertionError("unreachable")

    def answer(self, asked: str, got: dict[str, Any]) -> None:
        """Refuse permission: there is no one to ask. The agent's own settings say what it may do."""
        if asked != "session/request_permission":
            error = {"code": -32601, "message": f"threads has no {asked}"}
            self.write({"id": got["id"], "error": error})
            return
        params = got["params"]
        self.refused.append(
            str((params.get("toolCall") or {}).get("title") or "a tool")
        )
        options = params.get("options") or []
        reject = next((o for o in options if o.get("kind") == "reject_once"), None)
        outcome = (
            {"outcome": "selected", "optionId": reject["optionId"]}
            if reject
            else {"outcome": "cancelled"}
        )
        self.write({"id": got["id"], "result": {"outcome": outcome}})


def hold(session: str) -> Any:
    """Wait until no other message to `session` is being answered by an agent that threads or
    delta tui started, and keep others waiting until what this gives is closed."""
    name = "".join(c for c in session if c.isascii() and (c.isalnum() or c == "-"))
    lock = (Path(tempfile.gettempdir()) / f"delta-session-{name}.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def message(thread: dict[str, Any], agent: str, typed: bool) -> str:
    """What the agent is told: what the thread is on and what is new in it. In a session open in a
    terminal (`typed`) only what the person would type there."""
    ctx = thread["context"]
    finished = [c for c in thread["comments"] if not c["unfinished"]]
    last = max((i for i, c in enumerate(finished) if c["agent"] == agent), default=-1)
    lines = [f"Comment on {thread['pageUrl']}", "", thread["lineText"]]
    if image := ctx.get("image_path"):
        lines += ["", f"Image file: {image}"]
    if not typed and (html := ctx.get("html")):
        lines += ["", "HTML:", html]
    for c in finished[last + 1 :]:
        who = "" if c["agent"] is None else f"{c['agent']}: "
        lines += ["", f"{who}{c['body']}"]
    if not typed:
        lines.append(RESPOND)
    return "\n".join(lines)
