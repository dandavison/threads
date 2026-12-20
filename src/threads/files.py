"""Files pulled from shared documents: the git worktree each is in, and the URL it
was pulled from."""

import re
import subprocess
from pathlib import Path

from threads.errors import die


def worktree(file: Path) -> tuple[Path, Path]:
    """The root and git directory of the worktree the file is in."""
    out = subprocess.run(
        [
            "git",
            "-C",
            str(file.parent),
            "rev-parse",
            "--show-toplevel",
            "--absolute-git-dir",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        die(f"{file} is not in a git repository; `threads` works only in one")
    root, git_dir = out.stdout.split("\n")[:2]
    return Path(root), Path(git_dir)


def frontmatter(file: Path) -> dict[str, str]:
    """The `key: value` lines of the file's frontmatter."""
    if not file.is_file():
        return {}
    m = re.match(r"---\n(.*?)\n---\n", file.read_text(), re.DOTALL)
    if not m:
        return {}
    return dict(re.findall(r"^([\w-]+):\s*(\S.*?)\s*$", m.group(1), re.MULTILINE))


def check_overwritable(file: Path, snapshot_markdown: str | None) -> None:
    """Refuse to overwrite edits that neither the pull's snapshot (whose Markdown
    is `snapshot_markdown`) nor git can restore."""
    if not file.exists() or file.read_text() == snapshot_markdown:
        return
    git = ["git", "-C", str(file.parent)]
    tracked = subprocess.run(
        [*git, "ls-files", "--error-unmatch", file.name],
        capture_output=True,
        check=False,
    )
    unmodified = subprocess.run(
        [*git, "diff", "--quiet", "HEAD", "--", file.name],
        capture_output=True,
        check=False,
    )
    if tracked.returncode == 0 and unmodified.returncode == 0:
        return
    die(
        f"{file} has edits since it was last pulled that git has not committed; "
        "commit them, or delete the file to discard them"
    )
