"""The native messaging host of the threads Chrome extension.

The extension shows a Notion page's delta threads beside the blocks they are on,
and starts and answers them. The threads are those of the file the page was
pulled to: a thread is on a line of the file, and on the page it is beside the
block that wrote the line. A line edited since the pull was written by no block
on the page, so its thread is on none.
"""

import json
import subprocess
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlparse

from threads.native_messaging import read_message, write_message
from threads.notion import sync
from threads.notion.api import NotionError, die, page_id_of
from threads.notion.render import TITLE, Document

# Where to look for pulled files.
SEARCH_ROOT = Path.home() / "src"


def notion_page_id(url: str) -> str:
    if urlparse(url).hostname not in ("www.notion.so", "notion.so"):
        die("threads works only on Notion pages")
    return page_id_of(url)


def find_pulled_file(url: str, root: Path) -> Path:
    """The file under `root` that the page at `url` was pulled to."""
    page_id = notion_page_id(url)
    found = subprocess.run(
        ["rg", "--files-with-matches", "--glob", "*.md", "^notion-url:", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode not in (0, 1):
        die(f"Couldn't search {root} for pulled files: {found.stderr.strip()}")
    files = sorted(
        Path(path)
        for path in found.stdout.splitlines()
        if (pulled_url := sync.url_in_frontmatter(Path(path)))
        and page_id_of(pulled_url) == page_id
    )
    if not files:
        die(
            f"No file under {root} was pulled from this page: `threads pull {url} <file>`"
        )
    if len(files) > 1:
        die(
            f"{len(files)} files under {root} were pulled from this page: "
            f"{', '.join(map(str, files))}. Delete all but one."
        )
    return files[0]


def line_of_block(pulled: Document, text: str, block_id: str) -> int:
    """The line (from 1) of `text`, the file as edited since `pulled`, that the
    block `block_id` wrote: the first of its own lines."""
    view = pulled.views.get(TITLE if block_id == pulled.page_id else block_id)
    if view is None:
        die("This block isn't in the file: pull the page again to comment on it")
    line = sync.file_line(pulled, text, view.own_start)
    if line is None:
        die("This block's line was edited since the last pull: push or pull first")
    return line


def block_of_line(pulled: Document, text: str, line: int) -> str | None:
    """The block that wrote line `line` (from 1) of `text`, the file as edited
    since `pulled`: the page for its title. None for a line edited since the pull,
    or written by no block."""
    i = sync.pulled_line(pulled, text, line)
    view = None if i is None else sync.view_of_line(pulled, i)
    if view is None:
        return None
    return pulled.page_id if view.id == TITLE else view.id


class Host:
    def __init__(self, search_root: Path) -> None:
        self.search_root = search_root
        # Each page's pulled file, found while the extension's panel is open.
        self.files: dict[str, Path] = {}

    def handle(self, request: object) -> dict[str, Any]:
        match request:
            case {"type": "threads", "url": str(url)}:
                return self.threads(self.file(url))
            case {
                "type": "comment",
                "url": str(url),
                "blockId": str(block_id),
                "body": str(body),
            }:
                file = self.file(url)
                line = line_of_block(
                    sync.load_snapshot(file), file.read_text(), block_id
                )
                path = self.relative(file)
                self.delta(file, ["comment", "--path", path, "--line", str(line)], body)
                return self.threads(file)
            case {
                "type": "reply",
                "url": str(url),
                "threadId": str(thread_id),
                "body": str(body),
            }:
                file = self.file(url)
                self.delta(file, ["reply", thread_id], body)
                return self.threads(file)
            case _:
                die(f"Invalid request: {request!r}")

    def file(self, url: str) -> Path:
        page_id = notion_page_id(url)
        file = self.files.get(page_id)
        if file is None or not file.is_file() or not self.pulled_from(file, page_id):
            file = self.files[page_id] = find_pulled_file(url, self.search_root)
        return file

    def pulled_from(self, file: Path, page_id: str) -> bool:
        pulled_url = sync.url_in_frontmatter(file)
        return pulled_url is not None and page_id_of(pulled_url) == page_id

    def threads(self, file: Path) -> dict[str, Any]:
        pulled = sync.load_snapshot(file)
        text = file.read_text()
        lines = text.removesuffix("\n").split("\n")
        path = self.relative(file)
        shown = json.loads(self.delta(file, ["show", "--json"]))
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
                    "blockId": None
                    if line is None
                    else block_of_line(pulled, text, line),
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
        root, _ = sync.worktree(file)
        return file.resolve().relative_to(root.resolve()).as_posix()

    def delta(self, file: Path, args: list[str], body: str = "") -> str:
        """Run `delta tui threads` on the workspace threads of the file's worktree,
        messaging an agent about each comment and reply."""
        root, _ = sync.worktree(file)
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
        except NotionError as e:
            response = {"error": str(e)}
        if isinstance(request, dict) and "id" in request:
            response = {**response, "id": request["id"]}
        write_message(stdout, response)
