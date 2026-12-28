"""The kinds of shared document threads works on: Notion pages and GitHub issues,
pulled by threads, and GitHub issues fetched by ctx into a context repo.

A backend pulls a document to a Markdown file, pushes the file's edits back, and
tells which part of the document's web page each line of the file came from, for
the Chrome extension. A page is in one file, or, from ctx, in a file per post.
"""

from pathlib import Path
from typing import Any, Protocol

from threads import files
from threads.errors import die

# Where a part of a document's web page is, as the Chrome extension finds it there:
# a Notion block's id, or a GitHub post and the index of a block in it.
type Anchor = dict[str, Any]


class Backend(Protocol):
    # How a file of this backend came to be, for the person: "pulled with threads".
    how: str
    # Which content script adapter finds anchors on this backend's pages.
    site: str

    def owns(self, url: str) -> bool: ...

    def pulled_url(self, frontmatter: dict[str, str]) -> str | None:
        """The URL a file with this frontmatter was pulled from, if this backend
        pulled it."""
        ...

    def search_pattern(self, url: str) -> str:
        """A regular expression for `rg` that matches a line of the frontmatter of
        each file the page at `url` was pulled to, and perhaps of others."""
        ...

    def check_page_files(self, files: list[Path]) -> None:
        """Refuse files that can't all hold the same page at once."""
        ...

    def file_for_anchor(self, files: list[Path], anchor: "Anchor") -> Path:
        """Which of the page's files holds the part of the page at `anchor`."""
        ...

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
    """In the order `for_url` tries them: a GitHub issue's URL is pulled by
    threads; ctx's files are only read."""
    from threads.ctx import CtxGitHubBackend
    from threads.github.backend import GitHubBackend
    from threads.notion.backend import NotionBackend
    from threads.web import WebPageBackend

    return [
        NotionBackend(profile),
        GitHubBackend(),
        CtxGitHubBackend(),
        WebPageBackend(),
    ]


def for_url(url: str, profile: str | None = None) -> Backend:
    for backend in backends(profile):
        if backend.owns(url):
            return checked(backend, profile)
    die("threads works on web pages")


def for_file(file: Path, profile: str | None = None) -> tuple[Backend, str]:
    """The backend of a pulled file, and the URL it was pulled from."""
    frontmatter = files.frontmatter(file)
    for backend in backends(profile):
        if url := backend.pulled_url(frontmatter):
            return checked(backend, profile), url
    die(f"{file} wasn't pulled with `threads pull`; pull it first")


def checked(backend: Backend, profile: str | None) -> Backend:
    from threads.notion.backend import NotionBackend

    if profile is not None and not isinstance(backend, NotionBackend):
        die("--profile is only for Notion pages")
    return backend


def one_file(files: list[Path]) -> None:
    """For a backend that pulls a page to one file."""
    if len(files) > 1:
        die(
            f"{len(files)} files were pulled from this page: "
            f"{', '.join(map(str, files))}. Delete all but one."
        )
