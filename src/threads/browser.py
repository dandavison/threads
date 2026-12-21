"""The native messaging host of the threads Chrome extension.

The extension shows a page's delta threads beside the parts of the page they are
on, and starts and answers them. The threads are those of the file the page was
pulled to: a thread is on a line of the file, and on the page it is beside the
part of the page that line came from, as the page's backend tells. A line edited
since the pull came from no part of the page, so its thread is on none.
"""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from threads import backend, files
from threads.backend import Backend
from threads.errors import ThreadsError, die
from threads.native_messaging import read_message, write_message

# Where to look for pulled files.
SEARCH_ROOT = Path.home() / "src"

# How long an agent working on a comment can show no sign of work before it is silent: delta's
# default comment-pulse-timeout, after which delta tui stops pulsing the thread.
SILENCE = timedelta(minutes=10)


def agent_state(work: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    """What an agent is doing about a thread, from what delta says (`threads show
    --json`): None, or one of

    - `waiting`, since a comment was sent, for an agent to be given it;
    - `working` on it, since it was given it, with its latest `progress`;
    - `silent` since it last showed it was working, for `SILENCE` or longer. delta
      can't tell an agent that stopped from one that is working without writing
      its progress.
    """
    match work:
        case None:
            return None
        case {"state": "waiting", "since": str(since)}:
            return {"state": "waiting", "since": since}
        case {"state": "working", "since": str(since), "active": str(active)}:
            if now - datetime.fromisoformat(active) >= SILENCE:
                return {"state": "silent", "since": active}
            return {
                "state": "working",
                "since": since,
                "progress": work.get("progress"),
            }
        case _:
            die(f"delta says an agent is doing something unknown: {work!r}")


def find_pulled_file(url: str, root: Path) -> tuple[Backend, Path]:
    """The page's backend, and the file under `root` that the page was pulled to."""
    b = backend.for_url(url)
    page = b.page_key(url)
    found = subprocess.run(
        ["rg", "--files-with-matches", "--glob", "*.md", f"^{b.url_key}:", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode not in (0, 1):
        die(f"Couldn't search {root} for pulled files: {found.stderr.strip()}")
    pulled = sorted(
        Path(path)
        for path in found.stdout.splitlines()
        if (pulled_url := files.frontmatter(Path(path)).get(b.url_key))
        and b.page_key(pulled_url) == page
    )
    if not pulled:
        die(
            f"No file under {root} was pulled from this page: `threads pull {url} <file>`"
        )
    if len(pulled) > 1:
        die(
            f"{len(pulled)} files under {root} were pulled from this page: "
            f"{', '.join(map(str, pulled))}. Delete all but one."
        )
    return b, pulled[0]


class Host:
    def __init__(self, search_root: Path) -> None:
        self.search_root = search_root
        # Each page's backend and pulled file, found while the side panel is open.
        self.pulled: dict[tuple[str, str], tuple[Backend, Path]] = {}

    def handle(self, request: object) -> dict[str, Any]:
        match request:
            case {"type": "threads", "url": str(url)}:
                return self.threads(*self.file(url))
            case {
                "type": "comment",
                "url": str(url),
                "anchor": dict(anchor),
                "body": str(body),
            }:
                b, file = self.file(url)
                line = b.line_of_anchor(file, anchor)
                path = self.relative(file)
                self.delta(file, ["comment", "--path", path, "--line", str(line)], body)
                return self.threads(b, file)
            case {
                "type": "reply",
                "url": str(url),
                "threadId": str(thread_id),
                "body": str(body),
            }:
                b, file = self.file(url)
                self.delta(file, ["reply", thread_id], body)
                return self.threads(b, file)
            case _:
                die(f"Invalid request: {request!r}")

    def file(self, url: str) -> tuple[Backend, Path]:
        b = backend.for_url(url)
        key = (b.url_key, b.page_key(url))
        cached = self.pulled.get(key)
        if cached is None or not self.still_pulled_from(*cached, key[1]):
            cached = self.pulled[key] = find_pulled_file(url, self.search_root)
        return cached

    def still_pulled_from(self, b: Backend, file: Path, page: str) -> bool:
        pulled_url = files.frontmatter(file).get(b.url_key)
        return pulled_url is not None and b.page_key(pulled_url) == page

    def threads(self, b: Backend, file: Path) -> dict[str, Any]:
        lines = file.read_text().removesuffix("\n").split("\n")
        path = self.relative(file)
        shown = json.loads(self.delta(file, ["show", "--json"]))
        now = datetime.now(UTC)
        threads = []
        for t in shown["threads"]:
            if t["path"] != path or t["subject"] != "line":
                continue
            line = t["line"]
            threads.append(
                {
                    "id": t["id"],
                    "line": line,
                    "lineText": None if line is None else lines[line - 1],
                    "anchor": None if line is None else b.anchor_of_line(file, line),
                    "agent": agent_state(t.get("agent"), now),
                    "comments": [
                        {
                            "id": c["id"],
                            "author": c["author"],
                            "agent": c["agent"],
                            "body": c["body"],
                            "createdAt": c["created_at"],
                            "unfinished": c["unfinished"],
                        }
                        for c in t["comments"]
                    ],
                }
            )
        return {"file": str(file), "threads": threads}

    def relative(self, file: Path) -> str:
        root, _ = files.worktree(file)
        return file.resolve().relative_to(root.resolve()).as_posix()

    def delta(self, file: Path, args: list[str], body: str = "") -> str:
        """Run `delta tui threads` on the workspace threads of the file's worktree,
        messaging an agent about each comment and reply."""
        root, _ = files.worktree(file)
        message = ["--message"] if args[0] in ("comment", "reply") else []
        done = subprocess.run(
            ["delta", "tui", "threads", *args, *message, "--workspace"],
            cwd=root,
            input=body,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            die(f"`delta tui threads {args[0]}` failed: {done.stderr.strip()}")
        return done.stdout


def serve(host: Host, stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Answer each message until the extension disconnects. A response carries
    its request's `id`."""
    while (request := read_message(stdin)) is not None:
        try:
            response = host.handle(request)
        except ThreadsError as e:
            response = {"error": str(e)}
        if isinstance(request, dict) and "id" in request:
            response = {**response, "id": request["id"]}
        write_message(stdout, response)
