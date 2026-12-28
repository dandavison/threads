"""GitHub issues fetched by ctx (`~/src/ctx`) into a context repo, as a backend
that only reads them: the person comments on the issue's page in Chrome, and the
agent whose context the repo is answers.

ctx writes one file per post: frontmatter, whose `link` is the post's URL, then a
line such as `### @dan on 2026-12-20T11:31:21Z (issuecomment-101)`, a blank line,
and the post's Markdown as GitHub has it. `ctx fetch` writes the files again from
GitHub and the person commits them, so the file as last committed stands for the
pull: a line the person edited since came from no part of the page.
"""

import re
import subprocess
from pathlib import Path

from threads import files, lines
from threads.backend import Anchor
from threads.errors import die
from threads.github.api import IssueRef, issue_ref
from threads.github.backend import search_pattern
from threads.github.blocks import blocks, similar

HEADER = re.compile(r"^### @\S+ on \S+ \((?:issue body|issuecomment-\d+)\)$")


class CtxGitHubBackend:
    how = "fetched by ctx"
    site = "github"

    def owns(self, url: str) -> bool:
        return issue_ref(url) is not None

    def ref(self, url: str) -> IssueRef:
        ref = issue_ref(url)
        if ref is None:
            die(f"Not a GitHub issue: {url}")
        return ref

    def page_key(self, url: str) -> str:
        return self.ref(url).key

    def pulled_url(self, frontmatter: dict[str, str]) -> str | None:
        link = frontmatter.get("link")
        is_issue = link is not None and issue_ref(link) is not None
        return link if frontmatter.get("provider") == "GitHub" and is_issue else None

    def search_pattern(self, url: str) -> str:
        return search_pattern("link", self.ref(url))

    def check_page_files(self, files: list[Path]) -> None:
        by_post: dict[str, list[Path]] = {}
        for file in files:
            by_post.setdefault(post_of(file), []).append(file)
        for same in by_post.values():
            if len(same) > 1:
                die(
                    f"{len(same)} context repos have the same post of this issue: "
                    f"{', '.join(map(str, same))}. threads can show the threads of "
                    "only one"
                )

    def file_for_anchor(self, files: list[Path], anchor: Anchor) -> Path:
        post = anchor.get("post")
        if post == "title":
            die(
                "The issue's title isn't in the context repo's files: comment on its "
                "description or a comment"
            )
        file = next((f for f in files if post_of(f) == post), None)
        if file is None:
            die(
                "This comment isn't in the context repo: add it to the repo's "
                "context.toml and run `ctx fetch`"
            )
        return file

    def show(self, url: str) -> None:
        die("Show a GitHub issue with `threads show`, which pulls it")

    def pull(self, url: str, file: Path, with_comments: bool) -> None:
        die(f"{file} is from ctx: fetch it again with `ctx fetch`")

    def push(self, file: Path, yes: bool, dry_run: bool) -> None:
        die(
            f"{file} is from ctx, which only reads GitHub. To edit the issue, pull it "
            "with `threads pull <url> <file>` and push that"
        )

    def pulled_markdown(self, file: Path) -> str:
        return committed(file)

    def url_of_line(self, file: Path, line: int) -> str:
        link = self.pulled_url(files.frontmatter(file))
        if link is None:
            die(f"{file} has no link to a GitHub issue")
        return link

    def line_of_anchor(self, file: Path, anchor: Anchor) -> int:
        index, text = anchor.get("index"), anchor.get("text")
        if not (isinstance(index, int) and isinstance(text, str)):
            die(f"Not a part of a GitHub issue: {anchor!r}")
        pulled, start = body_of(committed(file), file)
        in_post = blocks("\n".join(pulled[start:]).replace("\r", ""))
        if not 0 <= index < len(in_post):
            die(
                "This part of the issue isn't in the file: fetch it again with `ctx fetch`"
            )
        if not similar(in_post[index].text, text):
            die(
                "This part of the issue changed on GitHub since ctx fetched it: fetch "
                "it again with `ctx fetch`"
            )
        line = lines.file_line(pulled, file.read_text(), start + in_post[index].start)
        if line is None:
            die("This part's line was edited since ctx fetched it: undo the edit")
        return line

    def anchor_of_line(self, file: Path, line: int) -> Anchor | None:
        pulled, start = body_of(committed(file), file)
        i = lines.pulled_line(pulled, file.read_text(), line)
        if i is None or i < start:
            return None
        for index, block in enumerate(
            blocks("\n".join(pulled[start:]).replace("\r", ""))
        ):
            if block.start <= i - start < block.end:
                return {"post": post_of(file), "index": index, "text": block.text}
        return None


def post_of(file: Path) -> str:
    """The post a ctx file holds, as the extension names it: "issue" for the
    issue's description, or the comment's id."""
    key = files.frontmatter(file).get("key", "").strip("'\"")
    if not key:
        die(f"{file} has no key: fetch it again with `ctx fetch`")
    return "issue" if key == "body" else key


def body_of(text: str, file: Path) -> tuple[list[str], int]:
    """A ctx file's lines, and the index of the first line of its post's body."""
    found = text.removesuffix("\n").split("\n")
    end = next((i for i in range(1, len(found)) if found[i] == "---"), None)
    if found[0] != "---" or end is None or end + 1 >= len(found):
        die(f"{file} doesn't start as ctx writes a GitHub post: fetch it again")
    if not HEADER.match(found[end + 1]):
        die(
            f"{file} has no line saying whose post it is: fetch it again with `ctx fetch`"
        )
    return found, end + 3


def committed(file: Path) -> str:
    """The file as last committed, which is as `ctx fetch` wrote it, unless the
    person edited it and committed that; the file itself if never committed."""
    root, _ = files.worktree(file)
    rel = file.resolve().relative_to(root.resolve()).as_posix()
    shown = subprocess.run(
        ["git", "-C", str(root), "show", f"HEAD:{rel}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else file.read_text()
