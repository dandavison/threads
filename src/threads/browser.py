"""The native messaging host of the threads Chrome extension.

Stores web page comment threads in a local SQLite database (`store.py`), reports
which agents are running `threads listen` (`listeners.py`), sends threads to agent
sessions (`agents.py`), and runs progressive
page summaries (`summary.py`).
"""

import threading
from pathlib import Path
from typing import Any, BinaryIO

from threads import agents, listeners, summary
from threads.errors import ThreadsError, die
from threads.native_messaging import read_message, write_message
from threads.store import Store


class Host:
    def __init__(self, state_dir: Path | None = None) -> None:
        self.store = Store(state_dir)

    def handle(self, request: object) -> dict[str, Any]:
        match request:
            case {"type": "threads", "url": str(url)}:
                return {"threads": self.store.threads_for_page(url)}
            case {
                "type": "comment",
                "url": str(url),
                "anchor": dict(anchor),
                "body": str(body),
            }:
                self.send(self.store.comment(url, anchor, body), request.get("session"))
                return {"threads": self.store.threads_for_page(url)}
            case {
                "type": "reply",
                "url": str(url),
                "threadId": str(thread_id),
                "body": str(body),
            }:
                self.store.user_reply(thread_id, body)
                self.send(thread_id, request.get("session"))
                return {"threads": self.store.threads_for_page(url)}
            case {"type": "send", "url": str(url), "threadId": str(thread_id)}:
                self.send(thread_id, request.get("session"))
                return {"threads": self.store.threads_for_page(url)}
            case {"type": "pages"}:
                return {"pages": self.store.pages()}
            case {"type": "listeners", "url": str(url)}:
                return {"listeners": listeners.listening(self.store.state_dir, url)}
            case {"type": "sessions"}:
                return {
                    "sessions": agents.sessions(),
                    "worktrees": agents.worktrees(),
                }
            case {"type": "summary", "url": str(url), "blocks": list(blocks)}:
                return {"levels": summary.cached(self.store, url, blocks)}
            case {"type": "summarize", "url": str(url), "blocks": list(blocks)}:
                return {"levels": summary.summarize(self.store, url, blocks)}
            case _:
                die(f"Invalid request: {request!r}")

    def send(self, thread_id: str, session: object) -> None:
        """Send the thread to `session`, if one is given, rather than leave it for an agent that
        listens."""
        match session:
            case {"agent": str(agent), "session": str(id), **more}:
                if not self.store.give(thread_id, agent, id):
                    return  # An agent that listens has just taken it.
                cwd = more.get("dir")
                agents.start(thread_id, cwd if isinstance(cwd, str) else None)


def serve(host: Host, stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Answer each message until the extension disconnects. A response carries
    its request's `id`. Summaries, and listing sessions, run on a background thread
    so other requests aren't blocked."""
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
        if isinstance(request, dict) and request.get("type") in (
            "summarize",
            "sessions",
        ):
            threading.Thread(target=answer, args=(request,), daemon=True).start()
        else:
            answer(request)
