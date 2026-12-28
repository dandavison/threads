import subprocess
import sys
from pathlib import Path


def test_a_refused_push_says_why_without_a_traceback(tmp_path: Path) -> None:
    """A refusal is an error message, not a crash."""
    script = (
        "import sys\n"
        "from threads import cli\n"
        "from threads.errors import ThreadsError\n"
        "class Backend:\n"
        "    def push(self, *a): raise ThreadsError('the frontmatter has changed')\n"
        "cli.backend.for_file = lambda file, profile=None: (Backend(), 'url')\n"
        "sys.argv = ['threads', 'push', 'x.md']\n"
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
    """`threads push` with planning stubbed out to refuse."""
    script = (
        "import sys\n"
        "from threads import cli\n"
        "from threads.errors import ThreadsError\n"
        "class Backend:\n"
        "    def push(self, *a): raise ThreadsError('the frontmatter has changed')\n"
        "cli.backend.for_file = lambda file, profile=None: (Backend(), 'url')\n"
        f"sys.argv = ['threads', 'push', *{args!r}]\n"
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


def test_pull_imports_comment_threads_unless_told_not_to(tmp_path: Path) -> None:
    def pulled_with(args: list[str]) -> str:
        script = (
            "import sys\n"
            "from threads import cli\n"
            "class Backend:\n"
            "    def pull(self, url, file, with_comments): print(with_comments)\n"
            "cli.backend.for_url = lambda url, profile=None: Backend()\n"
            f"sys.argv = ['threads', 'pull', *{args!r}]\n"
            "cli.main()\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            check=True,
        )
        return result.stdout.strip()

    assert pulled_with(["https://www.notion.so/x", "x.md"]) == "True"
    assert pulled_with(["https://www.notion.so/x", "x.md", "--no-comments"]) == "False"


def sync_with(tmp_path: Path, file_text: str) -> subprocess.CompletedProcess:
    """`threads sync` on a file pulled as "pulled\\n", with pull and push stubbed."""
    (tmp_path / "x.md").write_text(file_text)
    script = (
        "import sys\n"
        "from threads import cli\n"
        "class Backend:\n"
        "    def pulled_markdown(self, file): return 'pulled\\n'\n"
        "    def pull(self, *a): print('pull')\n"
        "    def push(self, *a): print('push')\n"
        "cli.backend.for_file = lambda file, profile=None: (Backend(), 'url')\n"
        "sys.argv = ['threads', 'sync', 'x.md']\n"
        "cli.main()\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=True,
    )


def test_sync_pulls_a_file_without_edits(tmp_path: Path) -> None:
    result = sync_with(tmp_path, "pulled\n")
    assert result.stdout == "pull\n"
    assert result.stderr == "No edits since the last pull: pulling\n"


def test_sync_pushes_a_file_with_edits(tmp_path: Path) -> None:
    result = sync_with(tmp_path, "edited\n")
    assert result.stdout == "push\n"
    assert result.stderr == "Edits since the last pull: pushing\n"


def test_attach_starts_a_web_page_file_in_the_current_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
        cwd=repo,
        check=True,
    )
    url = "https://github.com/dandavison/delta-maintenance/issues/26"
    result = subprocess.run(
        [sys.executable, "-m", "threads.cli", "attach", url],
        cwd=repo,
        env={**__import__("os").environ, "THREADS_SEARCH_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    expected = repo / "pages/github.com/dandavison-delta-maintenance-issues-26.md"
    assert Path(result.stdout.strip()).resolve() == expected.resolve()
    assert f"page-url: {url}" in expected.read_text()
