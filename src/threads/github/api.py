"""GitHub issues, read and written with the `gh` command."""

import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from threads.errors import die

ISSUE_PATH = re.compile(r"^/([^/]+)/([^/]+)/issues/(\d+)/?$")


@dataclass(frozen=True)
class IssueRef:
    owner: str
    repo: str
    number: int

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}/issues/{self.number}"

    @property
    def key(self) -> str:
        """The same for every URL of the issue: GitHub ignores the case of names."""
        return f"{self.owner.lower()}/{self.repo.lower()}/{self.number}"

    @property
    def api_path(self) -> str:
        return f"repos/{self.owner}/{self.repo}/issues"


def issue_ref(url: str) -> IssueRef | None:
    parsed = urlparse(url)
    m = ISSUE_PATH.match(parsed.path) if parsed.hostname == "github.com" else None
    return IssueRef(m.group(1), m.group(2), int(m.group(3))) if m else None


@dataclass
class Post:
    """The issue's description (`id` "issue"), or a comment on it (its id)."""

    id: str
    author: str
    body: str


@dataclass
class Issue:
    url: str
    title: str
    posts: list[Post]


def normalize_body(body: str | None) -> str:
    """A body as the file holds it: GitHub keeps the line endings of the browser
    it was written in."""
    return (body or "").replace("\r\n", "\n").strip("\n")


class GitHub(Protocol):
    def issue(self, ref: IssueRef) -> Issue: ...

    def viewer(self) -> str:
        """The login of the person `gh` is logged in as."""
        ...

    def update_title(self, ref: IssueRef, title: str) -> None: ...

    def update_post(self, ref: IssueRef, post_id: str, body: str) -> None: ...


class Gh:
    def issue(self, ref: IssueRef) -> Issue:
        issue = self.api([f"{ref.api_path}/{ref.number}"])
        if "pull_request" in issue:
            die(f"{ref.url} is a pull request; threads works on issues")
        pages = self.api(
            [
                "--paginate",
                "--slurp",
                f"{ref.api_path}/{ref.number}/comments?per_page=100",
            ]
        )
        posts = [Post("issue", issue["user"]["login"], normalize_body(issue["body"]))]
        posts += [
            Post(str(c["id"]), c["user"]["login"], normalize_body(c["body"]))
            for page in pages
            for c in page
        ]
        return Issue(ref.url, issue["title"], posts)

    def viewer(self) -> str:
        return self.api(["user"])["login"]

    def update_title(self, ref: IssueRef, title: str) -> None:
        self.api(["-X", "PATCH", f"{ref.api_path}/{ref.number}"], {"title": title})

    def update_post(self, ref: IssueRef, post_id: str, body: str) -> None:
        path = (
            f"{ref.api_path}/{ref.number}"
            if post_id == "issue"
            else f"{ref.api_path}/comments/{post_id}"
        )
        self.api(["-X", "PATCH", path], {"body": body})

    def api(self, args: list[str], fields: dict[str, str] | None = None) -> Any:
        done = subprocess.run(
            ["gh", "api", *args, *(["--input", "-"] if fields is not None else [])],
            input=None if fields is None else json.dumps(fields),
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            die(f"`gh api {args[-1]}` failed: {done.stderr.strip()}")
        return json.loads(done.stdout)
