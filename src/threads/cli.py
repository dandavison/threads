"""`threads`: work on shared documents, Notion pages and GitHub issues, as Markdown
files, with comment threads on them in delta tui and in Chrome."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from threads import backend, browser, files
from threads.errors import ThreadsError

app = typer.Typer(
    help="Work on Notion pages and GitHub issues as Markdown files: pull a page to a "
    "file, edit it, and push the edits back.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 88},
)

Pause = Annotated[
    bool,
    typer.Option(
        "--pause",
        help="wait for Enter before exiting, for a window that closes on exit",
    ),
]

Profile = Annotated[
    str | None, typer.Option(help='Chrome profile logged into Notion, e.g. "Profile 1"')
]


@app.command()
def show(
    url: Annotated[str, typer.Argument(help="the page's URL")],
    profile: Profile = None,
) -> None:
    """Print a page as Markdown, followed by its comment threads. Writes no file."""
    backend.for_url(url, profile).show(url)


@app.command()
def pull(
    url_or_file: Annotated[
        str, typer.Argument(help="the page's URL, or a file pulled before")
    ],
    file: Annotated[
        Path | None, typer.Argument(help="the Markdown file to write")
    ] = None,
    with_comments: Annotated[
        bool,
        typer.Option(
            "--comments/--no-comments",
            help="import a Notion page's comment threads into delta tui's threads on "
            "the file",
        ),
    ] = True,
    profile: Profile = None,
) -> None:
    """Write a page to a Markdown file in a git repository: a Notion page, with its
    images in a directory beside the file named after it, or a GitHub issue, with
    its comments. Refuses to overwrite edits made since the last pull that git has
    not committed."""
    if file is None:
        file = Path(url_or_file)
        b, url = backend.for_file(file, profile)
    else:
        url = url_or_file
        b = backend.for_url(url, profile)
    b.pull(url, file.resolve(), with_comments)


@app.command()
def push(
    file: Annotated[Path, typer.Argument(help="a file written by `threads pull`")],
    yes: Annotated[bool, typer.Option("--yes", help="push without asking")] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="print the changes and stop")
    ] = False,
    pause: Pause = False,
    profile: Profile = None,
) -> None:
    """Push the file's edits since the pull to the page. Prints the changes and asks
    first, then rewrites the file as the page now is.

    A Notion page's edits are pushed as changes to the blocks edited. Push refuses:

    \b
    - a block changed in Notion since the pull;
    - deleting a block that has comment threads;
    - an edit that drops the text a comment thread is anchored to;
    - edits push can't make exactly (tables, images, ...).

    A GitHub issue's edits are pushed as new versions of its title and of each
    post edited: the description and comments. Push refuses:

    \b
    - a title or post changed on GitHub since the pull;
    - an edit to someone else's post;
    - changes to the lines that start each post."""

    def run() -> None:
        b, _ = backend.for_file(file, profile)
        b.push(file.resolve(), yes, dry_run)

    paused(run, pause)


@app.command(name="sync")
def sync_(
    file: Annotated[Path, typer.Argument(help="a file written by `threads pull`")],
    pause: Pause = False,
    profile: Profile = None,
) -> None:
    """Push the file if it has edits since the last pull, as `threads push` does,
    asking first; otherwise pull it, as `threads pull` does."""

    def run() -> None:
        path = file.resolve()
        b, url = backend.for_file(path, profile)
        if path.read_text() != b.pulled_markdown(path):
            print("Edits since the last pull: pushing", file=sys.stderr)
            b.push(path, False, False)
        else:
            print("No edits since the last pull: pulling", file=sys.stderr)
            b.pull(url, path, True)

    paused(run, pause)


@app.command(name="open")
def open_(
    location: Annotated[
        str,
        typer.Argument(
            metavar="FILE:LINE", help="a file written by `threads pull`, and a line"
        ),
    ],
) -> None:
    """Open the page in the browser at the block or comment a line of the file came
    from. The line can be one moved by edits since the last pull, but not one
    edited."""
    name, _, line = location.rpartition(":")
    if not name or not line.isdigit():
        raise ThreadsError(
            f"Couldn't open {location}: give a file and line as FILE:LINE"
        )
    path = Path(name).resolve()
    b, _ = backend.for_file(path)
    subprocess.run(["open", b.url_of_line(path, int(line))], check=True)


def paused(action: Callable[[], None], pause: bool) -> None:
    """Run `action`, and with `pause`, wait for Enter before returning, also after
    an error, which is then printed first."""
    try:
        action()
    except ThreadsError as e:
        if not pause:
            raise
        print(f"error: {e}", file=sys.stderr)
        wait_for_enter()
        raise typer.Exit(1) from e
    if pause:
        wait_for_enter()


def wait_for_enter() -> None:
    print("press enter ", end="", file=sys.stderr, flush=True)
    try:
        input()
    except EOFError:
        pass


@app.command()
def attach(
    url: Annotated[str, typer.Argument(help="the page's URL")],
) -> None:
    """Attach a web page to the current git repository's conversation, so that
    comments on the page in Chrome go to an agent listening here. Prints the
    page's file."""
    from threads.browser import SEARCH_ROOT, Host

    response = Host(SEARCH_ROOT).attach(url, str(Path.cwd()))
    for file in response["files"]:
        print(file)


@app.command()
def review(
    url_or_file: Annotated[
        str, typer.Argument(help="the page's URL, or a file pulled before")
    ],
    file: Annotated[
        Path | None, typer.Argument(help="the Markdown file to pull the page to")
    ] = None,
    profile: Profile = None,
) -> None:
    """Open a pulled file in delta tui. Given a URL, first pull the page to the
    file with its comment threads, as `threads pull` does."""
    if file is None:
        file = Path(url_or_file)
        if not file.is_file():
            raise ThreadsError(
                f"no file {file}; to pull a page, give its URL and a file"
            )
    else:
        backend.for_url(url_or_file, profile).pull(url_or_file, file.resolve(), True)
    root, _ = files.worktree(file.resolve())
    os.chdir(root)
    os.execvp("delta", ["delta", "tui", str(file.resolve())])


NATIVE_HOST = "threads"
# The id Chrome gives the extension, from the public key in extension/manifest.json.
EXTENSION_ID = "bpcaiabcecflebnbbdadomljopcbemnd"


@app.command()
def install_browser() -> None:
    """Let the threads Chrome extension run this command, by registering it with
    Chrome as a native messaging host. Load the extension itself from extension/
    in this repo, with "Load unpacked" at chrome://extensions."""
    hosts = (
        Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts"
    )
    if sys.platform != "darwin":
        raise ThreadsError("install-browser supports only macOS")
    # Chrome starts the host with a minimal PATH, and it needs delta and rg.
    wrapper = Path.home() / ".local/share/threads/native-host"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text(
        "#!/bin/sh\n"
        f"export PATH='{os.environ['PATH']}'\n"
        f"exec '{sys.executable}' -m threads.cli native-host \"$@\"\n"
    )
    wrapper.chmod(0o755)
    hosts.mkdir(parents=True, exist_ok=True)
    manifest = hosts / f"{NATIVE_HOST}.json"
    manifest.write_text(
        json.dumps(
            {
                "name": NATIVE_HOST,
                "description": "threads: comment threads on pulled Notion pages",
                "path": str(wrapper),
                "type": "stdio",
                "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
            },
            indent=2,
        )
        + "\n"
    )
    print(f"wrote {wrapper}\nwrote {manifest}", file=sys.stderr)


@app.command(hidden=True)
def native_host(
    chrome_args: Annotated[
        list[str] | None, typer.Argument(help="the arguments Chrome passes")
    ] = None,
) -> None:
    """Run as the extension's native messaging host, which Chrome starts."""
    browser.serve(
        browser.Host(browser.SEARCH_ROOT), sys.stdin.buffer, sys.stdout.buffer
    )


def print_agent_instructions(value: bool) -> None:
    if value:
        print(skill_text(), end="")
        raise typer.Exit()


@app.callback()
def options(
    agent_instructions: Annotated[
        bool,
        typer.Option(
            "--agent-instructions",
            help="Print the skill for agents using these commands, and exit.",
            callback=print_agent_instructions,
            is_eager=True,
        ),
    ] = False,
) -> None:
    pass


def skill_text() -> str:
    import re
    from importlib.resources import files

    group = typer.main.get_group(app)
    root = group.make_context("threads", [], resilient_parsing=True)

    def help_of(match: re.Match[str]) -> str:
        name = match.group(1)
        if not name:
            text = group.get_help(root)
        else:
            cmd = group.get_command(root, name)
            if cmd is None:
                raise ThreadsError(f"the skill refers to no command {name!r}")
            ctx = cmd.make_context(name, [], parent=root, resilient_parsing=True)
            text = cmd.get_help(ctx)
        return f"```\n{text}\n```"

    template = (files("threads") / "skill.md").read_text()
    return re.sub(r"\{\{help ?(\w*)\}\}", help_of, template)


def main() -> None:
    try:
        app()
    except ThreadsError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
