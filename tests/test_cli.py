import subprocess
import sys
from pathlib import Path


def test_a_refused_push_says_why_without_a_traceback(tmp_path: Path) -> None:
    """A refusal is an error message, not a crash."""
    from notion.plan import Refused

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
        [sys.executable, "-c", script], capture_output=True, text=True, cwd=tmp_path
    )
    assert Refused
    assert result.returncode == 1
    assert result.stderr == "error: the frontmatter has changed\n"
