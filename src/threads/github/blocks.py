"""The parts of a post on GitHub's issue page that hold text, found in the post's
Markdown with the lines each came from.

The Chrome extension finds a post's blocks on the page by the same rule, in the
same order (`extension/src/github.ts`): a paragraph, heading, code block or table
row, or a list item without paragraphs of its own, which GitHub renders without
a paragraph. A block on the page is the block at the same index here, if their
text is similar. Index and text are not enough when GitHub renders Markdown
that this parser doesn't know, such as footnotes or raw HTML: then the blocks
after it are at the wrong index, their text differs, and they are not found.
"""

import re
from collections import Counter
from dataclasses import dataclass

from markdown_it import MarkdownIt
from markdown_it.token import Token

MARKDOWN = MarkdownIt("commonmark").enable(["table", "strikethrough"])
# GitHub shows a link to an issue or commit by a short name, and other URLs in
# full, so URLs are not compared.
URL = re.compile(r"https?://\S+")
# A task list item's checkbox, which GitHub renders as a checkbox.
TASK = re.compile(r"^\[[ xX]\] ")


@dataclass(frozen=True)
class Block:
    start: int  # the first line of the post's body it came from (from 0)
    end: int  # after its last line
    text: str


def blocks(body: str) -> list[Block]:
    tokens = MARKDOWN.parse(body)
    out = []
    for i, t in enumerate(tokens):
        if t.map is None:
            continue
        start, end = t.map
        if t.type in ("paragraph_open", "heading_open"):
            text = inline_text(tokens[i + 1])
            if i > 0 and tokens[i - 1].type == "list_item_open":
                text = TASK.sub("", text)
            out.append(Block(start, end, clean(text)))
        elif t.type in ("fence", "code_block"):
            out.append(Block(start, end, clean(t.content)))
        elif t.type == "tr_open":
            cells = []
            for u in tokens[i + 1 :]:
                if u.type == "tr_close":
                    break
                if u.type == "inline":
                    cells.append(inline_text(u))
            out.append(Block(start, end, clean(" ".join(cells))))
    return out


def inline_text(token: Token) -> str:
    parts = []
    for child in token.children or []:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
    return "".join(parts)


def clean(text: str) -> str:
    return " ".join(text.split())


def similar(a: str, b: str) -> bool:
    """Whether two texts, without their URLs, have at least 80% of their words in
    common. The extension's `similar` is the same."""
    wa, wb = Counter(words(a)), Counter(words(b))
    longest = max(wa.total(), wb.total())
    return (wa & wb).total() >= 0.8 * longest


def words(text: str) -> list[str]:
    return re.findall(r"\w+", URL.sub("", text).lower())
