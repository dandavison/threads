"""Notion pages as a backend."""

import sys
from pathlib import Path
from urllib.parse import urlparse

from threads import lines
from threads.backend import Anchor, one_file
from threads.errors import die
from threads.notion import comments, sync
from threads.notion.api import Session, load_tree, page_id_of, page_url
from threads.notion.confirm import confirm
from threads.notion.render import TITLE, Document, display

# Notion serves its web app from both domains.
HOSTS = ("www.notion.so", "notion.so", "app.notion.com", "www.notion.com", "notion.com")


class NotionBackend:
    how = "pulled with threads"
    site = "notion"

    def __init__(self, profile: str | None) -> None:
        # The Chrome profile logged into Notion.
        self.profile = profile

    def owns(self, url: str) -> bool:
        return urlparse(url).hostname in HOSTS

    def page_key(self, url: str) -> str:
        return page_id_of(url)

    def pulled_url(self, frontmatter: dict[str, str]) -> str | None:
        return frontmatter.get("notion-url")

    def search_pattern(self, url: str) -> str:
        return "^notion-url:.*" + "-?".join(page_id_of(url).split("-"))

    def check_page_files(self, files: list[Path]) -> None:
        one_file(files)

    def file_for_anchor(self, files: list[Path], anchor: Anchor) -> Path:
        return files[0]

    def session(self) -> Session:
        return Session.from_chrome(self.profile)

    def show(self, url: str) -> None:
        session = self.session()
        tree = load_tree(session, page_id_of(url))
        doc = sync.document(session, tree, url, None)
        print(doc.markdown(), end="")
        threads = comments.threads_json(session, tree, doc)["threads"]
        if threads:
            print("\n## Comments\n")
        for t in threads:
            heading = (
                f'On "{t["quote"]}"'
                if "quote" in t
                else (f'On "{t["context"][:60]}"' if "context" in t else "On the page")
            )
            print(f"### {heading}{' (resolved)' if t['resolved'] else ''}\n")
            for c in t["comments"]:
                print(f"- **{c['author']}** ({c.get('created_at', '')}): {c['body']}")
            print()

    def pull(self, url: str, file: Path, with_comments: bool) -> None:
        sync.pull(self.session(), url, file, with_comments)

    def push(self, file: Path, yes: bool, dry_run: bool) -> None:
        session = self.session()
        pulled, tree, now, plan = sync.plan_push(session, file)
        if not plan:
            print("nothing to push", file=sys.stderr)
            return
        title = display((tree.page().get("properties") or {}).get("title"))
        if dry_run:
            sync.show_plan(pulled, plan, file)
            return
        if not yes and not confirm(pulled, plan, title, file):
            die("not pushed")
        pushed = sync.push(session, file, pulled, tree, now, plan)
        print(
            f"pushed {len(plan.ops)} change(s) to {page_url(pulled.page_id)}",
            file=sys.stderr,
        )
        if pushed.unexpected:
            print(
                "Notion renders the page differently from your file:", file=sys.stderr
            )
            sync.show_diff(pushed.unexpected)

    def pulled_markdown(self, file: Path) -> str:
        return sync.load_snapshot(file).markdown()

    def url_of_line(self, file: Path, line: int) -> str:
        return sync.url_of_line(sync.load_snapshot(file), file.read_text(), line)

    def line_of_anchor(self, file: Path, anchor: Anchor) -> int:
        block_id = anchor.get("blockId")
        if not isinstance(block_id, str):
            die(f"Not a Notion block: {anchor!r}")
        return line_of_block(sync.load_snapshot(file), file.read_text(), block_id)

    def anchor_of_line(self, file: Path, line: int) -> Anchor | None:
        block_id = block_of_line(sync.load_snapshot(file), file.read_text(), line)
        return None if block_id is None else {"blockId": block_id}


def line_of_block(pulled: Document, text: str, block_id: str) -> int:
    """The line (from 1) of `text`, the file as edited since `pulled`, that the
    block `block_id` wrote: the first of its own lines."""
    view = pulled.views.get(TITLE if block_id == pulled.page_id else block_id)
    if view is None:
        die("This block isn't in the file: pull the page again to comment on it")
    line = lines.file_line(pulled.lines, text, view.own_start)
    if line is None:
        die("This block's line was edited since the last pull: push or pull first")
    return line


def block_of_line(pulled: Document, text: str, line: int) -> str | None:
    """The block that wrote line `line` (from 1) of `text`, the file as edited
    since `pulled`: the page for its title. None for a line edited since the pull,
    or written by no block."""
    i = lines.pulled_line(pulled.lines, text, line)
    view = None if i is None else sync.view_of_line(pulled, i)
    if view is None:
        return None
    return pulled.page_id if view.id == TITLE else view.id
