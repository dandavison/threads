"""Following lines of a pulled file through the edits made since the pull."""

import difflib
from typing import Literal

from threads.errors import die

Opcode = tuple[Literal["replace", "delete", "insert", "equal"], int, int, int, int]


def pulled_line(pulled: list[str], text: str, line: int) -> int | None:
    """The index in `pulled`, the file's lines as pulled, of line `line` (from 1)
    of `text`, the file as edited since; None if the line was edited since."""
    lines = text.removesuffix("\n").split("\n")
    if not 1 <= line <= len(lines):
        die(f"No line {line}: the file has {len(lines)} lines.")
    j = line - 1
    tag, i1, _, j1, _ = next(
        op for op in alignment(pulled, lines) if op[3] <= j < op[4]
    )
    return i1 + j - j1 if tag == "equal" else None


def file_line(pulled: list[str], text: str, i: int) -> int | None:
    """The line (from 1) of `text`, the file as edited since the pull, that
    `pulled[i]` is on now; None if it was edited since."""
    lines = text.removesuffix("\n").split("\n")
    tag, i1, _, j1, _ = next(
        op for op in alignment(pulled, lines) if op[1] <= i < op[2]
    )
    return j1 + i - i1 + 1 if tag == "equal" else None


def alignment(pulled: list[str], lines: list[str]) -> list[Opcode]:
    return difflib.SequenceMatcher(None, pulled, lines, autojunk=False).get_opcodes()
