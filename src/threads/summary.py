"""Summaries of a web page, in levels, each about half as long as the one before:
prose, then bullets under section headings, then the headings alone.

The extension sends the page as a list of its blocks: an id, the HTML tag and the
text of each. An agent, started for the request with the skill `summary.md` and
the context of the conversation's repo, writes the levels; they are checked here,
and the agent is told what was wrong and tries again. The summary is kept beside
the page's file, with the blocks it was made from: it is shown only while the page
has the same blocks.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from threads import files
from threads.errors import ThreadsError, die

type Block = dict[str, str]
type Level = dict[str, Any]

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
# How long a level may be, as a part of the level before it. The last level, the
# headings alone, may be as short as the page's headings are.
SHORTEST = 0.3
LONGEST = 0.7
TRIES = 3
# A model of the owner's `agent` command (`agent-models.toml`).
MODEL = os.environ.get("THREADS_SUMMARY_MODEL", "sonnet")
SKILL = Path(__file__).with_name("summary.md")


def summary_file(page_file: Path) -> Path:
    return page_file.with_suffix(".summary.json")


def cached(page_file: Path, blocks: list[Block]) -> list[Level] | None:
    """The page's summary, if one was made from these blocks."""
    file = summary_file(page_file)
    if not file.is_file():
        return None
    kept = json.loads(file.read_text())
    if kept.get("blocks") != blocks:
        return None
    check(blocks, kept["levels"])
    return kept["levels"]


def summarize(page_file: Path, url: str, blocks: list[Block]) -> list[Level]:
    """Have an agent summarize the page, and keep the summary beside its file."""
    check_blocks(blocks)
    root, _ = files.worktree(page_file)
    request = prompt(url, blocks, root)
    asked = request
    error: ThreadsError | None = None
    for _ in range(TRIES):
        answer = run_agent(asked, root)
        try:
            levels = parse(answer)
            check(blocks, levels)
        except ThreadsError as e:
            asked = (
                f"{request}\n\n# Your last answer\n\n{answer}\n\n"
                f"It can't be used: {e}. Answer again."
            )
            error = e
            continue
        summary_file(page_file).write_text(
            json.dumps({"blocks": blocks, "levels": levels}, indent=2) + "\n"
        )
        return levels
    die(f"The agent didn't write a summary that threads can show: {error}")


def prompt(url: str, blocks: list[Block], root: Path) -> str:
    # The skill without its frontmatter, which is for harnesses that load it as a skill.
    parts = [re.sub(r"\A---\n.*?\n---\n+", "", SKILL.read_text(), flags=re.DOTALL)]
    if (root / "context.toml").is_file():
        parts += ["# The conversation's context", render_context(root)]
    parts += [
        "# The page",
        url,
        "\n".join(f"{b['id']} {b['tag']}: {b['text']}" for b in blocks),
    ]
    return "\n\n".join(parts)


def render_context(root: Path) -> str:
    """The context of the conversation's repo, a ctx context repo."""
    done = subprocess.run(
        ["ctx", "render", "--dirty"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        die(f"Couldn't render the context of {root}: {done.stderr.strip()}")
    return done.stdout


def run_agent(prompt: str, cwd: Path) -> str:
    """The answer of an agent started for this prompt alone, without tools."""
    try:
        done = subprocess.run(
            ["agent", "run", "-m", MODEL, "--no-tools"],
            cwd=cwd,
            input=prompt,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        die("Couldn't start an agent: install the `agent` command")
    if done.returncode != 0:
        die(f"The agent failed: {done.stderr.strip()[-500:]}")
    return done.stdout


def parse(answer: str) -> Any:
    found = re.search(r"\{.*\}", answer, re.DOTALL)
    try:
        parsed = json.loads(found.group(0)) if found else None
    except json.JSONDecodeError as e:
        die(f"the answer isn't JSON: {e}")
    if not isinstance(parsed, dict) or "levels" not in parsed:
        die('the answer isn\'t a JSON object {"levels": [...]}')
    return parsed["levels"]


def check_blocks(blocks: object) -> None:
    if not (
        isinstance(blocks, list)
        and blocks
        and all(
            isinstance(b, dict)
            and all(isinstance(b.get(k), str) for k in ("id", "tag", "text"))
            for b in blocks
        )
    ):
        die("This page has no text to summarize")


def check(blocks: list[Block], levels: object) -> None:
    """Refuse a summary the extension can't show, or whose levels don't each halve
    the one before."""
    by_id = {b["id"]: b for b in blocks}
    if not isinstance(levels, list) or not levels:
        die("A summary must have at least one level")

    def known(n: int, id: object) -> Block:
        if not isinstance(id, str) or id not in by_id:
            die(f"Level {n} is about {id}, which the page doesn't have")
        return by_id[id]

    lengths = []
    after_bullets = False
    for n, level in enumerate(levels, 1):
        last = n == len(levels)
        match level:
            case {"prose": dict(prose)}:
                if after_bullets:
                    die(f"Level {n} is prose after a level of bullets")
                if last:
                    die("The last level must be only headings")
                for id, text in prose.items():
                    known(n, id)
                    if not (text is None or isinstance(text, str)):
                        die(f"Level {n} gives {id} text that isn't a string or null")
                length = sum(
                    len(prose[b["id"]] or "") if b["id"] in prose else len(b["text"])
                    for b in blocks
                )
            case {"sections": list(sections)}:
                after_bullets = True
                length = 0
                for section in sections:
                    match section:
                        case {"heading": str(id), "bullets": list(bullets)}:
                            if known(n, id)["tag"] not in HEADINGS:
                                die(
                                    f"Level {n} has a section under {id}, which isn't "
                                    "a heading"
                                )
                            length += len(by_id[id]["text"])
                        case {
                            "heading": {"text": str(text), "before": before_id},
                            "bullets": list(bullets),
                        }:
                            known(n, before_id)
                            length += len(text)
                        case _:
                            die(
                                f"Level {n} has a section without a heading and bullets"
                            )
                    if last and bullets:
                        die("The last level must be only headings")
                    for bullet in bullets:
                        match bullet:
                            case {"text": str(text), "blocks": list(ids)} if ids:
                                for id in ids:
                                    known(n, id)
                                length += len(text)
                            case _:
                                die(
                                    f"Level {n} has a bullet without text and the "
                                    "blocks it summarizes"
                                )
            case _:
                die(f"Level {n} is neither prose nor sections")
        lengths.append(length)

    before, before_name = sum(len(b["text"]) for b in blocks), "the page"
    for n, length in enumerate(lengths, 1):
        ratio = length / before if before else 0
        if ratio > LONGEST or (n < len(lengths) and ratio < SHORTEST):
            die(
                f"Level {n} is {ratio:.0%} as long as {before_name}: make it about "
                "half as long"
            )
        before, before_name = length, f"level {n}"
