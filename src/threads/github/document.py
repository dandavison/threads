"""An issue as a Markdown file: its title, then each post after a line marking
whose it is, such as `<!-- comment 101 by @dan -->`."""

import re
from dataclasses import dataclass

from threads.errors import die
from threads.github.api import Issue, Post

MARKER = re.compile(r"^<!-- (?:issue|comment (\d+)) by @([\w.-]+(?:\[bot\])?) -->$")


def marker(post: Post) -> str:
    kind = "issue" if post.id == "issue" else f"comment {post.id}"
    return f"<!-- {kind} by @{post.author} -->"


def name(post: Post) -> str:
    return "the issue's description" if post.id == "issue" else f"comment {post.id}"


@dataclass
class Layout:
    """Where each part of an issue is in its file's lines (from 0)."""

    lines: list[str]
    title: int
    # Each post's marker line, and its body's first line and the line after it.
    posts: list[tuple[Post, int, int, int]]


def layout(issue: Issue) -> Layout:
    lines = ["---", f"github-url: {issue.url}", "---", "", f"# {issue.title}"]
    posts = []
    for post in issue.posts:
        lines += ["", marker(post)]
        mark = len(lines) - 1
        if post.body:
            lines += ["", *post.body.split("\n")]
            posts.append((post, mark, mark + 2, len(lines)))
        else:
            posts.append((post, mark, mark + 1, mark + 1))
    return Layout(lines, 4, posts)


def render(issue: Issue) -> str:
    return "\n".join(layout(issue).lines) + "\n"


def check_markers(issue: Issue) -> None:
    for post in issue.posts:
        if any(MARKER.match(line) for line in post.body.split("\n")):
            die(
                f"Couldn't pull: {name(post)} has a line like the lines that start each "
                "comment in the file. Change it on GitHub"
            )


def parse(text: str, url: str) -> Issue:
    """An issue's file as edited. Each post's author is the one its marker has."""
    lines = text.removesuffix("\n").split("\n")
    if lines[:3] != ["---", f"github-url: {url}", "---"]:
        die("Couldn't push: the frontmatter changed. Undo that change")
    title = next((i for i in range(3, len(lines)) if lines[i].strip()), None)
    if title is None or not lines[title].startswith("# "):
        die("Couldn't push: the title must be the first line after the frontmatter")
    marks = [i for i in range(title + 1, len(lines)) if MARKER.match(lines[i])]
    if any(line.strip() for line in lines[title + 1 : marks[0] if marks else None]):
        die(
            "Couldn't push: there is text between the title and the issue's description"
        )
    posts = []
    for n, i in enumerate(marks):
        m = MARKER.match(lines[i])
        assert m
        end = marks[n + 1] if n + 1 < len(marks) else len(lines)
        body = "\n".join(lines[i + 1 : end]).strip("\n")
        posts.append(Post(m.group(1) or "issue", m.group(2), body))
    return Issue(url, lines[title].removeprefix("# "), posts)
