"""SQLite store for web page threads, messages, images, and summaries."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from threads.errors import ThreadsError
from threads.store import SILENCE, Store, page_key

URL = "https://news.ycombinator.com/item?id=123#456"
PAGE = "https://news.ycombinator.com/item?id=123"

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def anchor(
    exact: str, prefix: str = "said: ", suffix: str = " Then"
) -> dict[str, object]:
    return {
        "quote": {"exact": exact, "prefix": prefix, "suffix": suffix},
        "selector": "#456 > td > div.comment",
        "context": {
            "title": "Ask HN: Durable agents?",
            "ancestors": ["div.comment", "td.default", "tr#456.athing.comtr"],
            "html": f"<div class='comment'>{exact}</div>",
        },
    }


def image_anchor(data: bytes | None = PNG) -> dict[str, object]:
    image: dict[str, str] = {"url": "https://example.com/table.png?w=1080"}
    if data is not None:
        image |= {"type": "image/png", "data": base64.b64encode(data).decode()}
    return {
        "image": "https://example.com/table.png",
        "selector": "#main > figure > img",
        "context": {
            "title": "Ask HN: Durable agents?",
            "ancestors": ["img", "figure", "main#main"],
            "html": '<img src="https://example.com/table.png" alt="A table">',
            "alt": "A table",
            "image": image,
        },
    }


def test_page_key_strips_fragment_and_rejects_non_web_urls() -> None:
    assert page_key(URL) == PAGE
    assert page_key("https://Example.COM") == "https://example.com/"
    with pytest.raises(ThreadsError, match="web pages"):
        page_key("file:///tmp/notes.html")


def test_comment_claim_progress_and_reply_lifecycle(tmp_path: Path) -> None:
    store = Store(tmp_path)
    tid = store.comment(URL, anchor("Durable execution is overrated."), "Is it?")

    [thread] = store.threads_for_page(PAGE)
    assert thread["id"] == tid
    assert thread["lineText"] == "> Durable execution is overrated."
    assert thread["agent"]["state"] == "waiting"
    assert store.pages() == [{"url": PAGE, "threads": 1}]

    claimed = store.claim_next(url=PAGE, agent="bot")
    assert claimed is not None
    assert claimed["id"] == tid
    assert store.claim_next(url=PAGE, agent="bot") is None

    [working] = store.threads_for_page(PAGE)
    assert working["agent"]["state"] == "working"

    store.progress(tid, "Checking the docs.", agent="bot")
    [with_progress] = store.threads_for_page(PAGE)
    assert with_progress["agent"]["progress"] == "Checking the docs."
    assert any(c["unfinished"] for c in with_progress["comments"])

    # Silent after SILENCE with no progress
    future = datetime.now(UTC) + SILENCE + timedelta(seconds=1)
    [silent] = store.threads_for_page(PAGE, now=future)
    assert silent["agent"]["state"] == "silent"

    store.reply(tid, "No, it is essential.", agent="bot")
    [done] = store.threads_for_page(PAGE)
    assert done["agent"] is None
    assert not any(c["unfinished"] for c in done["comments"])
    assert [c["body"] for c in done["comments"]] == ["Is it?", "No, it is essential."]


def test_user_reply_enqueues_new_message(tmp_path: Path) -> None:
    store = Store(tmp_path)
    tid = store.comment(URL, anchor("One."), "First?")
    store.claim_next(agent="bot")
    store.reply(tid, "Answer.", agent="bot")

    store.user_reply(tid, "Follow-up?")
    [thread] = store.threads_for_page(PAGE)
    assert thread["agent"]["state"] == "waiting"
    claimed = store.claim_next(url=PAGE, agent="bot")
    assert claimed is not None
    assert claimed["comments"][-1]["body"] == "Follow-up?"


def test_image_comment_saves_image_in_state_dir(tmp_path: Path) -> None:
    store = Store(tmp_path)
    tid = store.comment(URL, image_anchor(), "What is this?")
    [thread] = store.threads_for_page(PAGE)
    assert thread["id"] == tid
    assert thread["lineText"] == "> Image: A table"
    saved = Path(thread["context"]["image_path"])
    assert saved.name == f"{hashlib.sha256(PNG).hexdigest()[:16]}.png"
    assert saved.read_bytes() == PNG


def test_image_without_downloaded_data_is_refused(tmp_path: Path) -> None:
    store = Store(tmp_path)
    with pytest.raises(ThreadsError, match="Couldn.t download the image"):
        store.comment(URL, image_anchor(None), "What is this?")


PAGE_ANCHOR: dict[str, object] = {
    "page": True,
    "context": {"title": "Ask HN: Durable agents?"},
}


def test_a_comment_can_be_on_the_whole_page(tmp_path: Path) -> None:
    store = Store(tmp_path)
    thread_id = store.comment(URL, PAGE_ANCHOR, "What is this about?")
    [thread] = store.threads_for_page(URL)
    assert thread["id"] == thread_id
    assert thread["anchor"] == {"page": True}
    assert thread["lineText"] == ""
    assert thread["context"] == {"title": "Ask HN: Durable agents?"}
