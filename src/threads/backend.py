"""The kinds of shared document threads works on: Notion pages and GitHub issues.

A backend pulls a document to a Markdown file, pushes the file's edits back, and
tells which part of the document's web page each line of the file came from, for
the Chrome extension.
"""

from pathlib import Path
from typing import Any, Protocol

from threads import files
from threads.errors import die

# Where a part of a document's web page is, as the Chrome extension finds it there:
# a Notion block's id, or a GitHub post and the index of a block in it.
type Anchor = dict[str, Any]


class Backend(Protocol):
    # The frontmatter key of the URL a file was pulled from.
    url_key: str

    def owns(self, url: str) -> bool: ...

    def page_key(self, url: str) -> str:
        """What every URL of the same document has in common."""
        ...

    def show(self, url: str) -> None: ...

    def pull(self, url: str, file: Path, with_comments: bool) -> None: ...

    def push(self, file: Path, yes: bool, dry_run: bool) -> None: ...

    def pulled_markdown(self, file: Path) -> str:
        """The file as it was last pulled."""
        ...

    def url_of_line(self, file: Path, line: int) -> str:
        """The URL of the part of the document that line `line` (from 1) came from."""
        ...

    def line_of_anchor(self, file: Path, anchor: Anchor) -> int:
        """The line (from 1) of the file that the part of the page at `anchor` wrote."""
        ...

    def anchor_of_line(self, file: Path, line: int) -> Anchor | None:
        """The part of the page that line `line` (from 1) of the file came from;
        None if the line was edited since the pull, or came from no part of it."""
        ...


def backends(profile: str | None) -> list[Backend]:
    from threads.github.backend import GitHubBackend
    from threads.notion.backend import NotionBackend

    return [NotionBackend(profile), GitHubBackend()]


def for_url(url: str, profile: str | None = None) -> Backend:
    for backend in backends(profile):
        if backend.owns(url):
            return checked(backend, profile)
    die("threads works on Notion pages and GitHub issues")


def for_file(file: Path, profile: str | None = None) -> tuple[Backend, str]:
    """The backend of a pulled file, and the URL it was pulled from."""
    frontmatter = files.frontmatter(file)
    for backend in backends(profile):
        if backend.url_key in frontmatter:
            return checked(backend, profile), frontmatter[backend.url_key]
    die(f"{file} wasn't pulled with `threads pull`; pull it first")


def checked(backend: Backend, profile: str | None) -> Backend:
    if profile is not None and backend.url_key != "notion-url":
        die("--profile is only for Notion pages")
    return backend
