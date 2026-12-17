import subprocess
import sys
from pathlib import Path


def test_a_refused_push_says_why_without_a_traceback(tmp_path: Path) -> None:
    """A refusal is an error message, not a crash."""
    script = (
        "import sys\n"
        "from notion import cli\n"
        "from notion.plan import Refused\n"
        "def push(*a, **k): raise Refused('the frontmatter has changed')\n"
        "cli.sync.plan_push = push\n"
        "cli.Session.from_chrome = classmethod(lambda cls, profile=None: None)\n"
        "sys.argv = ['notion', 'push', 'x.md']\n"
        "cli.main()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == "error: the frontmatter has changed\n"


def run_push(
    tmp_path: Path, args: list[str], stdin: str
) -> subprocess.CompletedProcess:
    """`notion push` with planning stubbed out to refuse."""
    script = (
        "import sys\n"
        "from notion import cli\n"
        "from notion.plan import Refused\n"
        "def push(*a, **k): raise Refused('the frontmatter has changed')\n"
        "cli.sync.plan_push = push\n"
        "cli.Session.from_chrome = classmethod(lambda cls, profile=None: None)\n"
        f"sys.argv = ['notion', 'push', *{args!r}]\n"
        "cli.main()\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )


def test_pause_waits_for_enter_after_an_error_and_keeps_its_status(
    tmp_path: Path,
) -> None:
    """For running push in a window that closes when it exits."""
    result = run_push(tmp_path, ["--pause", "x.md"], "\n")
    assert result.returncode == 1
    assert result.stderr == "error: the frontmatter has changed\npress enter "
