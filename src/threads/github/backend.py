"""GitHub issues as a backend: an issue's title, description and comments are
pulled to one file, and edits to them pushed back."""

import dataclasses
import difflib
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

from threads import files, lines
from threads.backend import Anchor, one_file
from threads.errors import die
from threads.github.api import Gh, GitHub, Issue, IssueRef, Post, issue_ref
from threads.github.blocks import blocks, similar
from threads.github.document import check_markers, layout, name, parse, render


def ask(question: str) -> bool:
    if not sys.stdin.isatty():
        print(
            "not asking: stdin is not a terminal; pass --yes to push", file=sys.stderr
        )
        return False
    return input(f"{question} [y/N] ").strip().lower() == "y"


class GitHubBackend:
    how = "pulled with threads"
    site = "github"

    def __init__(
        self, github: GitHub | None = None, confirm: Callable[[str], bool] = ask
    ) -> None:
        self.github = github or Gh()
        self.confirm = confirm

    def owns(self, url: str) -> bool:
        return issue_ref(url) is not None

    def page_key(self, url: str) -> str:
        return self.ref(url).key

    def pulled_url(self, frontmatter: dict[str, str]) -> str | None:
        return frontmatter.get("github-url")

    def search_pattern(self, url: str) -> str:
        return search_pattern("github-url", self.ref(url))

    def check_page_files(self, files: list[Path]) -> None:
        one_file(files)

    def file_for_anchor(self, files: list[Path], anchor: Anchor) -> Path:
        return files[0]

    def ref(self, url: str) -> IssueRef:
        ref = issue_ref(url)
        if ref is None:
            die(f"Not a GitHub issue: {url}")
        return ref

    def show(self, url: str) -> None:
        print(render(self.github.issue(self.ref(url))), end="")

    def pull(self, url: str, file: Path, with_comments: bool) -> None:
        if not with_comments:
            die("--no-comments is only for Notion pages")
        issue = self.github.issue(self.ref(url))
        check_markers(issue)
        snapshot = snapshot_path(file)
        files.check_overwritable(
            file, render(load(snapshot)) if snapshot.exists() else None
        )
        write(file, issue)

    def push(self, file: Path, yes: bool, dry_run: bool) -> None:
        """Push the edited title and posts. GitHub has no conditional update, so an
        edit someone makes on GitHub between push's check and its write is lost."""
        pulled = load_snapshot(file)
        text = file.read_text()
        edited = parse(text, pulled.url)
        if [(p.id, p.author) for p in edited.posts] != [
            (p.id, p.author) for p in pulled.posts
        ]:
            die(
                "Couldn't push: the lines that start each comment, such as "
                "`<!-- comment 101 by @dan -->`, changed. Undo that change"
            )
        title = edited.title if edited.title != pulled.title else None
        changed = [
            (old, new.body)
            for old, new in zip(pulled.posts, edited.posts, strict=True)
            if new.body != old.body
        ]
        if title is None and not changed:
            print("nothing to push", file=sys.stderr)
            return
        viewer = self.github.viewer()
        issue_author = pulled.posts[0].author
        if title is not None and issue_author != viewer:
            die(
                f"Couldn't push the title: the issue is @{issue_author}'s. Undo the edit"
            )
        for old, _ in changed:
            if old.author != viewer:
                die(
                    f"Couldn't push your edit to {name(old)}: it is @{old.author}'s. "
                    "Undo the edit"
                )
        show_diff(render(pulled), text, file)
        if dry_run:
            return
        count = len(changed) + (title is not None)
        if not yes and not self.confirm(f"Push {count} change(s) to {pulled.url}?"):
            die("not pushed")
        ref = self.ref(pulled.url)
        remote = self.github.issue(ref)
        remote_posts = {p.id: p for p in remote.posts}
        if title is not None and remote.title != pulled.title:
            die(changed_on_github("the title"))
        for old, _ in changed:
            now = remote_posts.get(old.id)
            if now is None or now.body != old.body:
                die(changed_on_github(name(old)))
        if title is not None:
            self.github.update_title(ref, title)
        for old, body in changed:
            self.github.update_post(ref, old.id, body)
        write(file, self.github.issue(ref))
        print(f"pushed {count} change(s) to {pulled.url}", file=sys.stderr)

    def pulled_markdown(self, file: Path) -> str:
        return render(load_snapshot(file))

    def url_of_line(self, file: Path, line: int) -> str:
        pulled = load_snapshot(file)
        found = layout(pulled)
        i = lines.pulled_line(found.lines, file.read_text(), line)
        if i is None:
            die(
                f"Couldn't open line {line}: it was edited since the last pull. "
                "Open a line near it, or push first."
            )
        for post, mark, _, end in found.posts:
            if mark <= i < end and post.id != "issue":
                return f"{pulled.url}#issuecomment-{post.id}"
        return pulled.url

    def line_of_anchor(self, file: Path, anchor: Anchor) -> int:
        post_id, index, text = (
            anchor.get("post"),
            anchor.get("index"),
            anchor.get("text"),
        )
        if not (
            isinstance(post_id, str)
            and isinstance(index, int)
            and isinstance(text, str)
        ):
            die(f"Not a part of a GitHub issue: {anchor!r}")
        pulled = load_snapshot(file)
        found = layout(pulled)
        if post_id == "title":
            i, expected = found.title, pulled.title
        else:
            post = next(((p, s) for p, _, s, _ in found.posts if p.id == post_id), None)
            if post is None:
                die(
                    "This comment isn't in the file: pull the issue again to comment on it"
                )
            in_post = blocks(post[0].body)
            if not 0 <= index < len(in_post):
                die("This part of the issue isn't in the file: pull the issue again")
            i, expected = post[1] + in_post[index].start, in_post[index].text
        if not similar(expected, text):
            die(
                "This part of the issue changed on GitHub since the pull: pull the "
                "issue again to comment on it"
            )
        line = lines.file_line(found.lines, file.read_text(), i)
        if line is None:
            die("This part's line was edited since the last pull: push or pull first")
        return line

    def anchor_of_line(self, file: Path, line: int) -> Anchor | None:
        pulled = load_snapshot(file)
        found = layout(pulled)
        i = lines.pulled_line(found.lines, file.read_text(), line)
        if i is None:
            return None
        if i == found.title:
            return {"post": "title", "index": 0, "text": pulled.title}
        for post, _, start, end in found.posts:
            if start <= i < end:
                for index, block in enumerate(blocks(post.body)):
                    if block.start <= i - start < block.end:
                        return {"post": post.id, "index": index, "text": block.text}
        return None


def search_pattern(key: str, ref: IssueRef) -> str:
    """A frontmatter line `key: <url>` with the issue's URL, in any case, with or
    without a fragment."""
    path = re.escape(f"github.com/{ref.owner}/{ref.repo}/issues/{ref.number}")
    return f"(?i)^{key}:\\s*https://{path}(#|\\s|$)"


def changed_on_github(what: str) -> str:
    return (
        f"Couldn't push: {what} changed on GitHub since the pull. Commit your edits, "
        "pull, and redo them"
    )


def show_diff(old: str, new: str, file: Path) -> None:
    diff = difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        "pulled",
        str(file),
    )
    sys.stdout.writelines(diff)


def snapshot_path(file: Path) -> Path:
    root, git_dir = files.worktree(file)
    return git_dir / "threads" / f"{file.resolve().relative_to(root.resolve())}.json"


def load(snapshot: Path) -> Issue:
    data = json.loads(snapshot.read_text())
    return Issue(data["url"], data["title"], [Post(**p) for p in data["posts"]])


def load_snapshot(file: Path) -> Issue:
    snapshot = snapshot_path(file)
    if not snapshot.exists():
        die(f"{file} wasn't pulled with `threads pull`. Pull it first")
    return load(snapshot)


def write(file: Path, issue: Issue) -> None:
    """Write the file, and the pull's snapshot under the worktree's git directory."""
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(render(issue))
    snapshot = snapshot_path(file)
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text(json.dumps(dataclasses.asdict(issue), indent=1) + "\n")
