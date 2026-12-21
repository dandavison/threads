"""Any other web page, as a backend: one that is not a Notion page or GitHub issue.

Nothing is pulled. A page's file, in the repo of the conversation the person is
having with an agent, records each part of the page they commented on: its text,
with some text before and after it, and a CSS selector, on a line such as
`<!-- part {...} -->`, then a quote of the text, on whose line the delta thread
is, then what the page showed there, for the agent. A part can also be an image,
found by its URL; the image is saved in a directory beside the file, named after
it, and shown in the file, so that the agent can look at it.
"""

import base64
import binascii
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from threads import files
from threads.backend import Anchor, one_file
from threads.errors import die
from threads.notion.backend import HOSTS as NOTION_HOSTS

PART = re.compile(r"^<!-- part (\{.*\}) -->$")
# How much of a part's text and HTML the file shows the agent.
QUOTE_CHARS = 300
HTML_CHARS = 2000


class WebPageBackend:
    how = "commented on with threads"

    def owns(self, url: str) -> bool:
        from threads.github.api import issue_ref

        u = urlsplit(url)
        return (
            u.scheme in ("http", "https")
            and u.hostname not in NOTION_HOSTS
            and issue_ref(url) is None
        )

    def page_key(self, url: str) -> str:
        """The URL without its fragment, which a page's links to its own parts change."""
        u = urlsplit(url)
        return urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", u.query, ""))

    def pulled_url(self, frontmatter: dict[str, str]) -> str | None:
        return frontmatter.get("page-url")

    def search_pattern(self, url: str) -> str:
        # Every page's file: there are few, and `pulled_url` tells which is this page's.
        return "^page-url:"

    def check_page_files(self, files: list[Path]) -> None:
        one_file(files)

    def file_for_anchor(self, files: list[Path], anchor: Anchor) -> Path:
        return files[0]

    def page_file(self, repo: Path, url: str) -> Path:
        """Where a page's file goes in the conversation's repo."""
        u = urlsplit(self.page_key(url))
        where = u.path + (f"?{u.query}" if u.query else "")
        name = re.sub(r"[^A-Za-z0-9]+", "-", where).strip("-")[:80] or "index"
        return repo / "pages" / u.netloc / f"{name}.md"

    def start_file(self, url: str, file: Path, anchor: Anchor) -> None:
        context = anchor.get("context") or {}
        title = context.get("title") or self.page_key(url)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"---\npage-url: {self.page_key(url)}\n---\n\n# {title}\n")

    def show(self, url: str) -> None:
        die("A web page isn't pulled: threads keeps a file of what you commented on")

    def pull(self, url: str, file: Path, with_comments: bool) -> None:
        die(f"{file} isn't pulled: it is threads' record of what you commented on")

    def push(self, file: Path, yes: bool, dry_run: bool) -> None:
        die(f"{file} isn't pulled: there is nothing to push")

    def pulled_markdown(self, file: Path) -> str:
        return file.read_text()

    def url_of_line(self, file: Path, line: int) -> str:
        url = self.pulled_url(files.frontmatter(file))
        if url is None:
            die(f"{file} has no page-url")
        return url

    def line_of_anchor(self, file: Path, anchor: Anchor) -> int:
        """The line quoting the part of the page at `anchor`: the part's section, or a
        new section added for it."""
        record = part_record(anchor)
        lines = file.read_text().removesuffix("\n").split("\n")
        for i, line in enumerate(lines):
            if (m := PART.match(line)) and json.loads(m.group(1)) == record:
                return i + 2
        lines += ["", f"<!-- part {json.dumps(record, ensure_ascii=False)} -->"]
        quote_line = len(lines) + 1
        if "image" in record:
            alt = " ".join(str((anchor.get("context") or {}).get("alt") or "").split())
            saved = save_image(file, anchor)
            lines += [f"> Image: {alt}".rstrip(), "", f"![{alt}]({saved})"]
        else:
            lines.append(f"> {one_line(record['quote']['exact'])}")
        lines += ["", *context_lines(anchor)]
        file.write_text("\n".join(lines) + "\n")
        return quote_line

    def anchor_of_line(self, file: Path, line: int) -> Anchor | None:
        lines = file.read_text().removesuffix("\n").split("\n")
        if not 2 <= line <= len(lines):
            return None
        m = PART.match(lines[line - 2])
        if m is None:
            return None
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None


def part_record(anchor: Anchor) -> dict[str, Any]:
    """What finds the part on the page again: its text, with the text around it, or
    an image's URL; and a CSS selector."""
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


IMAGE_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/avif": "avif",
    "image/svg+xml": "svg",
}


def save_image(file: Path, anchor: Anchor) -> str:
    """Save the image the extension downloaded for a part of the page in the
    directory beside the file named after it: its path, relative to the file."""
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
    directory = file.with_suffix("")
    directory.mkdir(exist_ok=True)
    (directory / name).write_bytes(content)
    return f"{directory.name}/{name}"


def one_line(text: str) -> str:
    line = " ".join(text.split())
    if not line:
        return "(no text)"
    return line if len(line) <= QUOTE_CHARS else f"{line[:QUOTE_CHARS]}…"


def context_lines(anchor: Anchor) -> list[str]:
    """What the page showed at the part, for the agent."""
    context = anchor.get("context") or {}
    out = [f"- Element: `{anchor['selector']}`"]
    if image := context.get("image"):
        out.append(f"- Image: {image.get('url')}")
    if ancestors := context.get("ancestors"):
        out.append(f"- Within: {' < '.join(map(str, ancestors[:8]))}")
    if selection := context.get("selection"):
        out.append(f"- Selected: {one_line(str(selection))}")
    if html := context.get("html"):
        html = str(html)
        if len(html) > HTML_CHARS:
            html = f"{html[:HTML_CHARS]}…"
        out += ["", "````html", html, "````"]
    return out
