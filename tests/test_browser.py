"""The native messaging host for the threads Chrome extension."""

import io
from pathlib import Path

from tests.test_store import PAGE, URL, anchor
from threads.browser import Host, serve
from threads.native_messaging import read_message, write_message


def test_comment_reply_and_pages_over_host(tmp_path: Path) -> None:
    host = Host(tmp_path)
    assert host.handle({"type": "threads", "url": URL}) == {"threads": []}

    created = host.handle(
        {
            "type": "comment",
            "url": URL,
            "anchor": anchor("One."),
            "body": "Question?",
        }
    )
    [thread] = created["threads"]
    assert thread["lineText"] == "> One."
    assert [(c["agent"], c["body"]) for c in thread["comments"]] == [
        (None, "Question?")
    ]
    assert host.handle({"type": "pages"}) == {"pages": [{"url": PAGE, "threads": 1}]}

    replied = host.handle(
        {
            "type": "reply",
            "url": URL,
            "threadId": thread["id"],
            "body": "Follow-up",
        }
    )
    [thread] = replied["threads"]
    assert [c["body"] for c in thread["comments"]] == ["Question?", "Follow-up"]


def test_github_issue_and_notion_pages_work_directly(tmp_path: Path) -> None:
    host = Host(tmp_path)
    for url in (
        "https://github.com/dandavison/delta-maintenance/issues/26",
        "https://www.notion.so/acme/Draft-4138fc5677388094b495e58760a3112c",
    ):
        response = host.handle(
            {
                "type": "comment",
                "url": url,
                "anchor": anchor("Paragraph."),
                "body": "Discuss",
            }
        )
        assert [t["lineText"] for t in response["threads"]] == ["> Paragraph."]


def test_serve_answers_messages_and_returns_errors(tmp_path: Path) -> None:
    stdin = io.BytesIO()
    write_message(stdin, {"id": 1, "type": "bogus"})
    write_message(stdin, {"id": 2, "type": "threads", "url": "file:///tmp/notes.html"})
    write_message(stdin, {"id": 3, "type": "threads", "url": URL})
    stdin.seek(0)
    stdout = io.BytesIO()

    serve(Host(tmp_path), stdin, stdout)

    stdout.seek(0)
    first = read_message(stdout)
    second = read_message(stdout)
    third = read_message(stdout)
    assert isinstance(first, dict) and first["id"] == 1 and "error" in first
    assert (
        isinstance(second, dict)
        and second["id"] == 2
        and "web pages" in str(second["error"])
    )
    assert third == {"id": 3, "threads": []}
