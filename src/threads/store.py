"""SQLite store for web page comment threads, images, messages, and summaries.

All state lives under `STATE_DIR` (`~/.local/state/threads`, overrideable with
`THREADS_STATE_DIR` for tests). No git repo or local Markdown files are used.
"""

import base64
import binascii
import hashlib
import json
import os
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from threads.errors import die

STATE_DIR = Path(
    os.environ.get("THREADS_STATE_DIR") or Path.home() / ".local/state/threads"
)

# How long an agent working on a comment can show no sign of work before it is silent.
SILENCE = timedelta(minutes=10)
QUOTE_CHARS = 300
HTML_CHARS = 2000

IMAGE_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/avif": "avif",
    "image/svg+xml": "svg",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    page_url TEXT NOT NULL,
    page_title TEXT NOT NULL,
    anchor_json TEXT NOT NULL,
    context_json TEXT NOT NULL,
    quote_line TEXT NOT NULL,
    created_at TEXT NOT NULL,
    -- The agent session it is discussed in: the agent's name in delta's config, if known.
    session_id TEXT,
    session_agent TEXT
);
CREATE INDEX IF NOT EXISTS idx_threads_page_url ON threads(page_url);

CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    author TEXT NOT NULL,
    agent TEXT,
    body TEXT NOT NULL,
    unfinished INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_thread_id ON comments(thread_id);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    page_url TEXT NOT NULL,
    state TEXT NOT NULL,
    agent TEXT,
    created_at TEXT NOT NULL,
    claimed_at TEXT,
    active_at TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_state_page ON messages(state, page_url);
CREATE INDEX IF NOT EXISTS idx_messages_thread_id ON messages(thread_id);

CREATE TABLE IF NOT EXISTS summaries (
    page_url TEXT PRIMARY KEY,
    blocks_json TEXT NOT NULL,
    levels_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


# Columns a database made earlier may lack.
ADDED = [("threads", "session_id"), ("threads", "session_agent"), ("messages", "error")]


def page_key(url: str) -> str:
    """Normalize an http(s) URL by stripping its fragment and lowercasing the host."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        die("threads works on web pages (http or https URLs)")
    return urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", u.query, ""))


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def one_line(text: str) -> str:
    line = " ".join(text.split())
    if not line:
        return "(no text)"
    return line if len(line) <= QUOTE_CHARS else f"{line[:QUOTE_CHARS]}…"


def part_record(anchor: dict[str, Any]) -> dict[str, Any]:
    """What finds the part on the page again: text + surrounding context, or an image
    URL, plus a CSS selector; or that it is the whole page."""
    if anchor.get("page") is True:
        return {"page": True}
    quote, selector = anchor.get("quote"), anchor.get("selector")
    image = anchor.get("image")
    if isinstance(image, str) and isinstance(selector, str):
        return {"image": image, "selector": selector}
    if not (
        isinstance(quote, dict)
        and all(isinstance(quote.get(k), str) for k in ("exact", "prefix", "suffix"))
        and isinstance(selector, str)
    ):
        die(f"Not a part of a web page: {anchor!r}")
    return {
        "quote": {k: quote[k] for k in ("exact", "prefix", "suffix")},
        "selector": selector,
    }


def save_image(state_dir: Path, anchor: dict[str, Any]) -> Path:
    """Save the image downloaded by the extension under `<state_dir>/images/`."""
    image = (anchor.get("context") or {}).get("image") or {}
    url, data, kind = image.get("url"), image.get("data"), image.get("type")
    if not isinstance(data, str):
        die(f"Couldn't download the image at {url}: comment on it again")
    if kind not in IMAGE_TYPES:
        die(f"{url} is a {kind} file, which threads can't show the agent as an image")
    try:
        content = base64.b64decode(data, validate=True)
    except binascii.Error:
        die(f"Couldn't download the image at {url}: comment on it again")
    name = f"{hashlib.sha256(content).hexdigest()[:16]}.{IMAGE_TYPES[kind]}"
    directory = state_dir / "images"
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / name
    dest.write_bytes(content)
    return dest


def agent_state(
    msg: sqlite3.Row | None, progress_body: str | None, now: datetime
) -> dict[str, Any] | None:
    if msg is None:
        return None
    state = msg["state"]
    if state == "failed":
        return {"state": "failed", "since": msg["active_at"], "error": msg["error"]}
    if state == "waiting":
        return {"state": "waiting", "since": msg["created_at"]}
    if state == "working":
        active = msg["active_at"] or msg["claimed_at"] or msg["created_at"]
        if now - datetime.fromisoformat(active) >= SILENCE:
            return {"state": "silent", "since": active}
        return {
            "state": "working",
            "since": msg["claimed_at"] or msg["created_at"],
            "progress": progress_body,
        }
    return None


class Store:
    def __init__(self, state_dir: Path | None = None) -> None:
        self.state_dir = state_dir or Path(
            os.environ.get("THREADS_STATE_DIR") or Path.home() / ".local/state/threads"
        )
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "threads.db"
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            for table, column in ADDED:
                have = conn.execute(f"PRAGMA table_info({table})").fetchall()
                if column not in {row["name"] for row in have}:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def comment(self, url: str, anchor: dict[str, Any], body: str) -> str:
        """Start a new thread on a part of `url`, or the whole page, and enqueue a message for an
        agent."""
        key = page_key(url)
        record = part_record(anchor)
        raw_context = dict(anchor.get("context") or {})
        title = str(raw_context.get("title") or key)
        context: dict[str, Any] = {"title": title}
        if selector := record.get("selector"):
            context["selector"] = selector
        if ancestors := raw_context.get("ancestors"):
            context["ancestors"] = list(ancestors[:8])
        if selection := raw_context.get("selection"):
            context["selection"] = one_line(str(selection))
        if html := raw_context.get("html"):
            html_str = str(html)
            context["html"] = (
                f"{html_str[:HTML_CHARS]}…" if len(html_str) > HTML_CHARS else html_str
            )

        if record.get("page"):
            quote_line = ""
        elif "image" in record:
            alt = " ".join(str(raw_context.get("alt") or "").split())
            image_path = save_image(self.state_dir, anchor)
            context["alt"] = alt
            context["image_url"] = (raw_context.get("image") or {}).get("url")
            context["image_path"] = str(image_path)
            quote_line = f"> Image: {alt}".rstrip()
        else:
            quote_line = f"> {one_line(record['quote']['exact'])}"

        thread_id = secrets.token_hex(4)
        comment_id = secrets.token_hex(6)
        ts = now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO threads
                    (id, page_url, page_title, anchor_json, context_json, quote_line, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    key,
                    title,
                    json.dumps(record, ensure_ascii=False),
                    json.dumps(context, ensure_ascii=False),
                    quote_line,
                    ts,
                ),
            )
            conn.execute(
                """
                INSERT INTO comments
                    (id, thread_id, author, agent, body, unfinished, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (comment_id, thread_id, "You", None, body, ts),
            )
            conn.execute(
                """
                INSERT INTO messages (thread_id, page_url, state, created_at)
                VALUES (?, ?, 'waiting', ?)
                """,
                (thread_id, key, ts),
            )
        return thread_id

    def user_reply(self, thread_id: str, body: str) -> None:
        """Add a human reply to an existing thread and enqueue a message for an agent."""
        ts = now_iso()
        comment_id = secrets.token_hex(6)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT page_url FROM threads WHERE id = ?", (thread_id,)
            ).fetchone()
            if row is None:
                die(f"No thread {thread_id}: it may have been deleted")
            conn.execute(
                """
                INSERT INTO comments
                    (id, thread_id, author, agent, body, unfinished, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (comment_id, thread_id, "You", None, body, ts),
            )
            conn.execute(
                """
                INSERT INTO messages (thread_id, page_url, state, created_at)
                VALUES (?, ?, 'waiting', ?)
                """,
                (thread_id, row["page_url"], ts),
            )

    def thread(self, thread_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM threads WHERE id = ?", (thread_id,))
            if row.fetchone() is None:
                die(f"No thread {thread_id}")
            return self._load_thread(conn, thread_id, datetime.now(UTC))

    def set_session(self, thread_id: str, agent: str | None, session: str) -> None:
        """Say which session the thread is discussed in."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE threads SET session_id = ?, session_agent = ? WHERE id = ?",
                (session, agent, thread_id),
            )

    def give(self, thread_id: str, agent: str, session: str) -> bool:
        """Give the thread's waiting messages to the agent's session, rather than to an agent
        that listens. False if it has none."""
        ts = now_iso()
        with self._connect() as conn:
            given = conn.execute(
                """
                UPDATE messages
                SET state = 'working', agent = ?, claimed_at = ?, active_at = ?
                WHERE thread_id = ? AND state = 'waiting'
                """,
                (agent, ts, ts, thread_id),
            )
        if given.rowcount == 0:
            return False
        self.set_session(thread_id, agent, session)
        return True

    def fail(self, thread_id: str, error: str) -> None:
        """Say why the thread's messages couldn't be answered."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM comments WHERE thread_id = ? AND unfinished = 1",
                (thread_id,),
            )
            conn.execute(
                """
                UPDATE messages SET state = 'failed', error = ?, active_at = ?
                WHERE thread_id = ? AND state = 'working'
                """,
                (error, now_iso(), thread_id),
            )

    def progress(self, thread_id: str, body: str, agent: str = "agent") -> None:
        """Record an agent's in-progress update on `thread_id`."""
        ts = now_iso()
        comment_id = secrets.token_hex(6)
        with self._connect() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM threads WHERE id = ?", (thread_id,)
                ).fetchone()
                is None
            ):
                die(f"No thread {thread_id}")
            conn.execute(
                "DELETE FROM comments WHERE thread_id = ? AND unfinished = 1",
                (thread_id,),
            )
            conn.execute(
                """
                INSERT INTO comments
                    (id, thread_id, author, agent, body, unfinished, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (comment_id, thread_id, agent, agent, body, ts),
            )
            conn.execute(
                """
                UPDATE messages
                SET active_at = ?, agent = COALESCE(agent, ?)
                WHERE thread_id = ? AND state = 'working'
                """,
                (ts, agent, thread_id),
            )

    def reply(self, thread_id: str, body: str, agent: str = "agent") -> None:
        """Post an agent's reply to `thread_id` and mark its messages done."""
        ts = now_iso()
        comment_id = secrets.token_hex(6)
        with self._connect() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM threads WHERE id = ?", (thread_id,)
                ).fetchone()
                is None
            ):
                die(f"No thread {thread_id}")
            conn.execute(
                "DELETE FROM comments WHERE thread_id = ? AND unfinished = 1",
                (thread_id,),
            )
            conn.execute(
                """
                INSERT INTO comments
                    (id, thread_id, author, agent, body, unfinished, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (comment_id, thread_id, agent, agent, body, ts),
            )
            conn.execute(
                """
                UPDATE messages
                SET state = 'done', active_at = ?
                WHERE thread_id = ? AND state IN ('waiting', 'working')
                """,
                (ts, thread_id),
            )

    def claim_next(
        self,
        url: str | None = None,
        agent: str | None = None,
        session: str | None = None,
    ) -> dict[str, Any] | None:
        """Atomically claim the oldest waiting message (for `url` or any page), for the agent
        listening in `session`, if known."""
        key = page_key(url) if url is not None else None
        conn = self._connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            if key is not None:
                msg = conn.execute(
                    """
                    SELECT id, thread_id FROM messages
                    WHERE state = 'waiting' AND page_url = ?
                    ORDER BY id ASC LIMIT 1
                    """,
                    (key,),
                ).fetchone()
            else:
                msg = conn.execute(
                    """
                    SELECT id, thread_id FROM messages
                    WHERE state = 'waiting'
                    ORDER BY id ASC LIMIT 1
                    """
                ).fetchone()
            if msg is None:
                conn.execute("COMMIT")
                return None
            ts = now_iso()
            conn.execute(
                """
                UPDATE messages
                SET state = 'working', agent = ?, claimed_at = ?, active_at = ?
                WHERE id = ?
                """,
                (agent, ts, ts, msg["id"]),
            )
            if session is not None:
                conn.execute(
                    "UPDATE threads SET session_id = ?, session_agent = NULL WHERE id = ?",
                    (session, msg["thread_id"]),
                )
            thread = self._load_thread(conn, msg["thread_id"], datetime.now(UTC))
            conn.execute("COMMIT")
            return thread
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def threads_for_page(
        self, url: str, now: datetime | None = None
    ) -> list[dict[str, Any]]:
        key = page_key(url)
        at = now or datetime.now(UTC)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM threads WHERE page_url = ? ORDER BY created_at ASC",
                (key,),
            ).fetchall()
            return [self._load_thread(conn, row["id"], at) for row in rows]

    def all_threads(
        self, url: str | None = None, now: datetime | None = None
    ) -> list[dict[str, Any]]:
        if url is not None:
            return self.threads_for_page(url, now=now)
        at = now or datetime.now(UTC)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM threads ORDER BY created_at ASC"
            ).fetchall()
            return [self._load_thread(conn, row["id"], at) for row in rows]

    def _load_thread(
        self, conn: sqlite3.Connection, thread_id: str, now: datetime
    ) -> dict[str, Any]:
        t = conn.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)).fetchone()
        comments = conn.execute(
            """
            SELECT id, author, agent, body, unfinished, created_at
            FROM comments WHERE thread_id = ? ORDER BY created_at ASC, rowid ASC
            """,
            (thread_id,),
        ).fetchall()
        msg = conn.execute(
            """
            SELECT * FROM messages
            WHERE thread_id = ? ORDER BY id DESC LIMIT 1
            """,
            (thread_id,),
        ).fetchone()
        progress_body = next(
            (c["body"] for c in reversed(comments) if c["unfinished"]), None
        )
        return {
            "id": t["id"],
            "pageUrl": t["page_url"],
            "pageTitle": t["page_title"],
            "lineText": t["quote_line"],
            "anchor": json.loads(t["anchor_json"]),
            "context": json.loads(t["context_json"]),
            "agent": agent_state(msg, progress_body, now),
            "session": {"id": t["session_id"], "agent": t["session_agent"]}
            if t["session_id"]
            else None,
            "comments": [
                {
                    "id": c["id"],
                    "author": c["author"],
                    "agent": c["agent"],
                    "body": c["body"],
                    "createdAt": c["created_at"],
                    "unfinished": bool(c["unfinished"]),
                }
                for c in comments
            ],
        }

    def pages(self) -> list[dict[str, Any]]:
        """Every page that has threads, with its thread count, for link marking."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT page_url, COUNT(*) AS threads
                FROM threads
                GROUP BY page_url
                ORDER BY page_url ASC
                """
            ).fetchall()
            return [{"url": r["page_url"], "threads": r["threads"]} for r in rows]

    def get_summary(
        self, url: str, blocks: list[dict[str, str]]
    ) -> list[dict[str, Any]] | None:
        key = page_key(url)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT blocks_json, levels_json FROM summaries WHERE page_url = ?",
                (key,),
            ).fetchone()
            if row is None or json.loads(row["blocks_json"]) != blocks:
                return None
            return json.loads(row["levels_json"])

    def save_summary(
        self,
        url: str,
        blocks: list[dict[str, str]],
        levels: list[dict[str, Any]],
    ) -> None:
        key = page_key(url)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO summaries (page_url, blocks_json, levels_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(page_url) DO UPDATE SET
                    blocks_json = excluded.blocks_json,
                    levels_json = excluded.levels_json,
                    created_at = excluded.created_at
                """,
                (
                    key,
                    json.dumps(blocks, ensure_ascii=False),
                    json.dumps(levels, ensure_ascii=False),
                    now_iso(),
                ),
            )
