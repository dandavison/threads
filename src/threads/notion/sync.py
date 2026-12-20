"""Pull a page into a Markdown file, and push the file's edits back.

The file can be anywhere in a git worktree. Its images go in a directory beside
it named after it (`dir/name/` for `dir/name.md`). Pull also writes a snapshot,
the Markdown as pulled and which lines each block wrote, under the worktree's git
directory (`.git/notion/dir/name.md.json`); push compares the file with it.
"""

import difflib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from threads import files, lines
from threads.errors import die, log
from threads.notion import apply as applying
from threads.notion import comments, richtext
from threads.notion.api import Session, Tree, load_tree, page_id_of, page_url
from threads.notion.parse import mark_read_only
from threads.notion.plan import Delete, Insert, Plan, Refused, Update, plan
from threads.notion.render import (
    TITLE,
    Content,
    Document,
    View,
    display,
    render,
    title_of,
)


def snapshot_path(file: Path) -> Path:
    root, git_dir = files.worktree(file)
    return git_dir / "notion" / f"{file.resolve().relative_to(root.resolve())}.json"


def url_in_frontmatter(file: Path) -> str | None:
    return files.frontmatter(file).get("notion-url")


def document(
    session: Session, tree: Tree, url: str, media_dir: Path | None
) -> Document:
    doc = render(tree, url)
    if media_dir:
        images = [v.id for v in doc.views.values() if v.kind == "image"]
        doc = render(tree, url, download_media(session, tree, images, media_dir))
    mark_read_only(doc)
    return doc


def pull(session: Session, url: str, file: Path, with_comments: bool) -> Document:
    file.parent.mkdir(parents=True, exist_ok=True)
    snapshot = snapshot_path(file)
    files.check_overwritable(
        file,
        json.loads(snapshot.read_text())["markdown"] if snapshot.exists() else None,
    )
    tree = load_tree(session, page_id_of(url))
    file.parent.mkdir(parents=True, exist_ok=True)
    doc = document(session, tree, url, file.with_suffix(""))
    write(file, doc)
    if with_comments:
        comments.import_into_delta(file, comments.threads_json(session, tree, doc))
    return doc


def write(file: Path, doc: Document) -> None:
    file.write_text(doc.markdown())
    snapshot = snapshot_path(file)
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text(json.dumps(doc.to_json(), indent=1) + "\n")


def download_media(
    session: Session, tree: Tree, images: list[str], media_dir: Path
) -> dict[str, str]:
    out: dict[str, str] = {}
    for bid in images:
        block = tree.blocks[bid]
        source = ((block.get("properties") or {}).get("source") or [[""]])[0][0]
        name = re.split(r"[:/]", source)[-1].split("?")[0] or "image"
        signed = session.post(
            "getSignedFileUrls",
            {
                "urls": [
                    {
                        "url": source,
                        "permissionRecord": {
                            "table": "block",
                            "id": bid,
                            "spaceId": tree.space_id,
                        },
                    }
                ]
            },
        )["signedUrls"][0]
        req = urllib.request.Request(
            signed,
            headers={
                "Cookie": f"token_v2={session.token}; file_token={session.file_token}"
            },
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
        media_dir.mkdir(parents=True, exist_ok=True)
        path = media_dir / f"{bid[:8]}-{name}"
        path.write_bytes(data)
        out[bid] = f"{media_dir.name}/{path.name}"
    return out


@dataclass
class Pushed:
    plan: Plan
    unexpected: list[str]  # differences between the file and Notion after the push


def load_snapshot(file: Path) -> Document:
    snapshot = snapshot_path(file)
    if not snapshot.exists():
        die(f"{file} wasn't pulled with `threads pull`. Pull it first")
    return Document.from_json(json.loads(snapshot.read_text()))


def plan_push(session: Session, file: Path) -> tuple[Document, Tree, Document, Plan]:
    pulled = load_snapshot(file)
    if url_in_frontmatter(file) != pulled.url:
        die(
            f"Couldn't push {file}: its notion-url isn't the page it was pulled from. "
            "Undo that change"
        )
    tree = load_tree(session, pulled.page_id)
    now = document(session, tree, pulled.url, None)
    return pulled, tree, now, plan(pulled, file.read_text(), now, tree)


def push(
    session: Session,
    file: Path,
    pulled: Document,
    tree: Tree,
    now: Document,
    the_plan: Plan,
) -> Pushed:
    check_unchanged_since_planned(session, tree, the_plan)
    applying.apply(session, pulled.page_id, pulled.space_id, the_plan)
    after_tree = load_tree(session, pulled.page_id)
    after = document(session, after_tree, pulled.url, file.with_suffix(""))
    problems = verify(the_plan, tree, now, after_tree, after)
    edited = file.read_text()
    write(file, after)
    if problems:
        die(
            "The push went through, but "
            + "; ".join(problems)
            + ". Check the page in Notion"
        )
    unexpected = list(
        difflib.unified_diff(
            edited.splitlines(), after.lines, "your file", "Notion now", lineterm=""
        )
    )
    return Pushed(the_plan, unexpected)


def check_unchanged_since_planned(session: Session, tree: Tree, the_plan: Plan) -> None:
    """Refuse if a block the plan changes has changed in Notion since the plan was
    made from `tree`, as while push asked whether to go ahead. A block's version
    rises with every change to it, including formatting the file doesn't show.
    The page's title is compared instead, as the page's version rises whenever a
    block is added under it."""
    line_of: dict[str, int] = {}
    for op in the_plan.ops:
        if isinstance(op, Insert):
            continue
        v = op.view
        ids = [v.id, v.toggle_id, v.code_id] if v.kind == "d2" else [v.id]
        for bid in ids:
            line_of[tree.page_id if bid == TITLE else bid] = v.own_start + 1
    current = session.records("block", list(line_of), missing_ok=True)
    for bid, line in line_of.items():
        then, now = tree.blocks[bid], current.get(bid)
        if bid == tree.page_id:
            changed = now is None or title_of(now) != title_of(then)
        else:
            changed = now is None or now.get("version") != then.get("version")
        if changed:
            raise Refused(
                f"Couldn't push line {line}: it has changed in Notion since your "
                "pull. Commit, pull, and redo your edit"
            )


def verify(
    the_plan: Plan, tree: Tree, now: Document, after_tree: Tree, after: Document
) -> list[str]:
    """Check that only the planned blocks changed, and that every comment thread
    is still on the page, anchored to its text."""
    problems = []
    touched = {op.view.id for op in the_plan.ops if not isinstance(op, Insert)}
    for vid, view in now.views.items():
        if vid in touched:
            continue
        a = after.views.get(vid)
        if a is None:
            problems.append(f"block {vid} is no longer on the page")
        elif (a.content and a.content.key()) != (view.content and view.content.key()):
            problems.append(f"block {vid} changed although the plan didn't change it")

    def properties(t: Tree) -> dict:
        return {
            k: v for k, v in (t.page().get("properties") or {}).items() if k != "title"
        }

    if properties(after_tree) != properties(tree):
        problems.append("the page's properties changed")
    for did, disc in tree.discussions.items():
        if disc.get("alive") is False:
            continue
        a = after_tree.discussions.get(did)
        parent = after_tree.blocks.get(str((a or {}).get("parent_id")))
        if (
            not a
            or a.get("alive") is False
            or not parent
            or parent.get("alive") is False
        ):
            problems.append(f"comment thread {did} is no longer on the page")
            continue
        if disc.get("context") and ["m", did] not in [
            d for seg in title_of(parent) if len(seg) > 1 for d in seg[1]
        ]:
            problems.append(f"comment thread {did} is no longer anchored to its text")
    return problems


def describe(pulled: Document, the_plan: Plan) -> list[str]:
    """The plan, one block change per line, for a person to check."""
    out = []
    for op in the_plan.ops:
        if isinstance(op, Update):
            v = op.view
            what = "diagram" if v.kind == "d2" else "title" if v.id == TITLE else v.kind
            line = f"Update {what} at line {v.own_start + 1}"
            if v.kind == "d2":
                line += ", replacing its image with one rendered from the new source"
            if op.threads:
                line += f" ({op.threads} comment thread(s) stay attached)"
            out.append(line)
        elif isinstance(op, Delete):
            out.append(f"Delete {op.view.kind} at line {op.view.own_start + 1}")
        else:
            out.append(f"Insert {op.new.kind}: {text_of(op.new).split(chr(10))[0]}")
    return out


def file_diff(pulled: Document, edited: str, name: str) -> list[str]:
    """The file's changes since the pull, as a unified diff."""
    return list(
        difflib.unified_diff(
            pulled.lines,
            edited.removesuffix("\n").split("\n"),
            f"a/{name}",
            f"b/{name}",
            lineterm="",
        )
    )


def show_diff(lines: list[str]) -> None:
    """Print a diff to stderr, rendered by delta if stderr is a terminal and
    delta is on PATH."""
    text = "\n".join(lines) + "\n"
    delta = shutil.which("delta")
    if delta and sys.stderr.isatty():
        subprocess.run(
            [delta, "--paging=never"],
            input=text,
            text=True,
            stdout=sys.stderr,
            check=False,
        )
    else:
        sys.stderr.write(text)


def text_of(content: Content) -> str:
    """The content as the file shows it."""
    if content.kind in ("code", "d2"):
        return display(content.title)
    return richtext.to_markdown(richtext.from_notion(content.title))


def show_plan(pulled: Document, the_plan: Plan, file: Path) -> None:
    root, _ = files.worktree(file)
    show_diff(file_diff(pulled, file.read_text(), str(file.relative_to(root))))
    for line in describe(pulled, the_plan):
        log(line)


def url_of_line(pulled: Document, text: str, line: int) -> str:
    """The URL of the block that line `line` (from 1) of `text`, the file as
    edited since `pulled`, came from; the page's URL for a line of no block."""
    i = lines.pulled_line(pulled.lines, text, line)
    if i is None:
        die(
            f"Couldn't open line {line}: it was edited since the last pull. "
            "Open a line near it, or push first."
        )
    view = view_of_line(pulled, i)
    url = page_url(pulled.page_id)
    if view is None or view.id == TITLE:
        return url
    return f"{url}#{view.id.replace('-', '')}"


def view_of_line(pulled: Document, i: int) -> View | None:
    """The innermost block that wrote `pulled.lines[i]`, if any did."""
    holding = [v for v in pulled.views.values() if v.start <= i < v.end]
    return min(holding, key=lambda v: v.end - v.start) if holding else None
