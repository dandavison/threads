"""The native messaging host of the threads Chrome extension.

The extension shows a page's delta threads beside the parts of the page they are
on, and starts and answers them. The threads are those of the file the page was
pulled to: a thread is on a line of the file, and on the page it is beside the
part of the page that line came from, as the page's backend tells. A line edited
since the pull came from no part of the page, so its thread is on none.
"""

import json
import os
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from threads import backend, files, listeners, summary
from threads.backend import Backend
from threads.errors import ThreadsError, die
from threads.native_messaging import read_message, write_message
from threads.web import WebPageBackend

# Where to look for pulled files: `THREADS_SEARCH_ROOT` is for the extension's tests.
SEARCH_ROOT = Path(os.environ.get("THREADS_SEARCH_ROOT") or Path.home() / "src")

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


def find_pulled_file(url: str, root: Path) -> tuple[Backend, list[Path]]:
    """The page's backend, and the files under `root` it was pulled to: one, or one
    per post for a GitHub issue in a context repo."""
    owners = [b for b in backend.backends(None) if b.owns(url)]
    if not owners:
        die("threads works on web pages")
    found = subprocess.run(
        [
            "rg",
            "--files-with-matches",
            "--glob",
            "*.md",
            *(arg for b in owners for arg in ("-e", b.search_pattern(url))),
            str(root),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode not in (0, 1):
        die(f"Couldn't search {root} for pulled files: {found.stderr.strip()}")
    pulled: dict[int, list[Path]] = {}
    for path in sorted(Path(p) for p in found.stdout.splitlines()):
        frontmatter = files.frontmatter(path)
        for n, b in enumerate(owners):
            pulled_url = b.pulled_url(frontmatter)
            if pulled_url and b.page_key(pulled_url) == b.page_key(url):
                pulled.setdefault(n, []).append(path)
                break
    if not pulled:
        web = next((b for b in owners if isinstance(b, WebPageBackend)), None)
        if web is not None:
            return web, []
        die(
            f"No file under {root} was pulled from this page: `threads pull {url} <file>`"
        )
    if len(pulled) > 1:
        both = ", and ".join(
            f"{owners[n].how} to {', '.join(map(str, group))}"
            for n, group in pulled.items()
        )
        die(
            f"This page was {both}. Delete one or the other: threads can show the "
            "threads of only one"
        )
    [(n, page_files)] = pulled.items()
    owners[n].check_page_files(page_files)
    return owners[n], page_files


class Host:
    def __init__(self, search_root: Path) -> None:
        self.search_root = search_root
        # Each page's backend and files, found while the side panel is open: finding
        # them takes a second. A post that ctx fetches while the panel is open is
        # found when the panel opens again, or when a comment on it is not.
        self.pulled: dict[str, tuple[Backend, list[Path]]] = {}

    def handle(self, request: object) -> dict[str, Any]:
        match request:
            case {"type": "threads", "url": str(url)}:
                return self.threads(*self.page(url))
            case {
                "type": "comment",
                "url": str(url),
                "anchor": dict(anchor),
                "body": str(body),
            }:
                b, page_files = self.page(url)
                if not page_files:
                    b, page_files = self.start_page(b, url, anchor, request.get("repo"))
                try:
                    file = b.file_for_anchor(page_files, anchor)
                except ThreadsError:
                    b, page_files = self.page(url, again=True)
                    file = b.file_for_anchor(page_files, anchor)
                line = b.line_of_anchor(file, anchor)
                path = self.relative(file)
                self.delta(file, ["comment", "--path", path, "--line", str(line)], body)
                return self.threads(b, page_files)
            case {
                "type": "reply",
                "url": str(url),
                "threadId": str(thread_id),
                "body": str(body),
            }:
                b, page_files = self.page(url)
                file = self.file_of_thread(page_files, thread_id)
                self.delta(file, ["reply", thread_id], body)
                return self.threads(b, page_files)
            case {"type": "attach", "url": str(url)}:
                return self.attach(url, request.get("repo"))
            case {"type": "pages"}:
                return {"pages": self.web_pages()}
            case {"type": "listeners", "repo": str(repo)}:
                return {"listeners": listeners.listening(Path(repo))}
            case {"type": "summary", "url": str(url), "blocks": list(blocks)}:
                file = self.web_page_file(url, request.get("repo"), start=False)
                return {"levels": file and summary.cached(file, blocks)}
            case {"type": "summarize", "url": str(url), "blocks": list(blocks)}:
                file = self.web_page_file(url, request.get("repo"), start=True)
                assert file is not None
                return {"levels": summary.summarize(file, url, blocks)}
            case _:
                die(f"Invalid request: {request!r}")

    def page(self, url: str, again: bool = False) -> tuple[Backend, list[Path]]:
        key = self.page_key(url)
        cached = self.pulled.get(key)
        if again or cached is None or not self.still_pulled_from(*cached, url):
            cached = self.pulled[key] = find_pulled_file(url, self.search_root)
        return cached

    def page_key(self, url: str) -> str:
        return backend.for_url(url).page_key(url)

    def web_pages(self) -> list[dict[str, Any]]:
        """Every web page in a conversation, with the repo it is in and how many
        threads it has: for marking the links to them on a page."""
        found = subprocess.run(
            [
                "rg",
                "--files-with-matches",
                "--glob",
                "*.md",
                "^page-url:",
                str(self.search_root),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if found.returncode not in (0, 1):
            die(f"Couldn't search {self.search_root} for pages: {found.stderr.strip()}")
        web = WebPageBackend()
        page_files = [
            Path(p)
            for p in sorted(found.stdout.splitlines())
            if web.pulled_url(files.frontmatter(Path(p)))
        ]
        pages = []
        for root, in_root in self.by_worktree(page_files).items():
            shown = json.loads(self.delta(in_root[0], ["show", "--json"]))["threads"]
            for file in in_root:
                path = self.relative(file)
                pages.append(
                    {
                        "url": web.pulled_url(files.frontmatter(file)),
                        "repo": str(root),
                        "threads": sum(
                            1
                            for t in shown
                            if t["kind"] == "line" and t["path"] == path
                        ),
                    }
                )
        return pages

    def attach(self, url: str, repo: object) -> dict[str, Any]:
        """Add a link to the conversation in `repo`, before anyone comments on its
        page, so that the page finds the conversation from any tab, window or Chrome
        profile: start its file there, if it has none."""
        b, page_files = self.page(url)
        if not page_files:
            b, page_files = self.start_page(b, url, {}, repo)
            return self.threads(b, page_files)
        roots = list(self.by_worktree(page_files))
        if (
            not isinstance(repo, str)
            or files.worktree(Path(repo) / "-")[0] not in roots
        ):
            die(
                f"This page is already in the conversation in {', '.join(map(str, roots))}"
            )
        return self.threads(b, page_files)

    def web_page_file(self, url: str, repo: object, start: bool) -> Path | None:
        """The file of a web page, which `start` starts in the conversation's repo
        if it has none."""
        b, page_files = self.page(url)
        if not isinstance(b, WebPageBackend):
            die(
                "threads summarizes web pages other than pulled Notion pages and GitHub issues"
            )
        if not page_files:
            if not start:
                return None
            b, page_files = self.start_page(b, url, {}, repo)
        return page_files[0]

    def start_page(
        self, b: Backend, url: str, anchor: dict[str, Any], repo: object
    ) -> tuple[Backend, list[Path]]:
        """Start the file of a web page that has none, in the repo of the conversation
        the side panel is in: the repo of the page it last showed in this tab."""
        if not isinstance(b, WebPageBackend):
            die(f"No file was pulled from this page: `threads pull {url} <file>`")
        if not isinstance(repo, str):
            die(
                "Comment on a pulled page in this tab first: threads sends this page's "
                "comments to the agent working there"
            )
        root, _ = files.worktree(Path(repo) / "-")
        file = b.page_file(root, url)
        b.start_file(url, file, anchor)
        self.pulled[self.page_key(url)] = (b, [file])
        return b, [file]

    def still_pulled_from(self, b: Backend, page_files: list[Path], url: str) -> bool:
        for file in page_files:
            pulled_url = (
                b.pulled_url(files.frontmatter(file)) if file.is_file() else None
            )
            if pulled_url is None or b.page_key(pulled_url) != b.page_key(url):
                return False
        return True

    def file_of_thread(self, page_files: list[Path], thread_id: str) -> Path:
        for in_root in self.by_worktree(page_files).values():
            for t in json.loads(self.delta(in_root[0], ["show", "--json"]))["threads"]:
                if t["id"] == thread_id:
                    for file in in_root:
                        if t["path"] == self.relative(file):
                            return file
        die(f"No thread {thread_id} on this page: it may have been deleted")

    def by_worktree(self, page_files: list[Path]) -> dict[Path, list[Path]]:
        grouped: dict[Path, list[Path]] = {}
        for file in page_files:
            grouped.setdefault(files.worktree(file)[0], []).append(file)
        return grouped

    def threads(self, b: Backend, page_files: list[Path]) -> dict[str, Any]:
        now = datetime.now(UTC)
        threads = []
        for in_root in self.by_worktree(page_files).values():
            shown = json.loads(self.delta(in_root[0], ["show", "--json"]))["threads"]
            for file in in_root:
                threads += self.file_threads(b, file, shown, now)
        return {
            "site": b.site,
            "files": [str(f) for f in page_files],
            "repos": [str(root) for root in self.by_worktree(page_files)],
            "threads": threads,
        }

    def file_threads(
        self, b: Backend, file: Path, shown: list[dict[str, Any]], now: datetime
    ) -> list[dict[str, Any]]:
        lines = file.read_text().removesuffix("\n").split("\n")
        path = self.relative(file)
        threads = []
        for t in shown:
            if t["kind"] != "line" or t["path"] != path:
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
        return threads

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
    its request's `id`. A summary takes an agent minutes to write, so it is
    answered when it is done, while the other requests are answered meanwhile; if
    the extension disconnects first, the summary is lost."""
    writing = threading.Lock()

    def answer(request: object) -> None:
        try:
            response = host.handle(request)
        except ThreadsError as e:
            response = {"error": str(e)}
        if isinstance(request, dict) and "id" in request:
            response = {**response, "id": request["id"]}
        with writing:
            write_message(stdout, response)

    while (request := read_message(stdin)) is not None:
        if isinstance(request, dict) and request.get("type") == "summarize":
            threading.Thread(target=answer, args=(request,), daemon=True).start()
        else:
            answer(request)
