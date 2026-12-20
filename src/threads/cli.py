"""`threads`: work on Notion pages as Markdown files, with comment threads on them
in delta tui and in Chrome."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from threads import browser
from threads.notion import comments, sync
from threads.notion.api import NotionError, Session, load_tree, page_id_of, page_url
from threads.notion.confirm import confirm
from threads.notion.render import display

app = typer.Typer(
    help="Work on Notion pages as Markdown files: pull a page to a file, edit it, "
    "and push the edits back as changes to just the blocks you edited.",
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
    session = Session.from_chrome(profile)
    tree = load_tree(session, page_id_of(url))
    doc = sync.document(session, tree, url, None)
    print(doc.markdown(), end="")
    threads = comments.threads_json(session, tree, doc)["threads"]
    if threads:
        print("\n## Comments\n")
    for t in threads:
        heading = (
            f'On "{t["quote"]}"'
            if "quote" in t
            else (f'On "{t["context"][:60]}"' if "context" in t else "On the page")
        )
        print(f"### {heading}{' (resolved)' if t['resolved'] else ''}\n")
        for c in t["comments"]:
            print(f"- **{c['author']}** ({c.get('created_at', '')}): {c['body']}")
        print()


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
            help="import the page's comment threads into delta tui's threads on "
            "the file",
        ),
    ] = True,
    profile: Profile = None,
) -> None:
    """Write a page to a Markdown file in a git repository, and its images to a
    directory beside it named after it. Refuses to overwrite edits made since the
    last pull that git has not committed."""
    if file is None:
        file = Path(url_or_file)
        url = sync.url_in_frontmatter(file)
        if not url:
            raise NotionError(f"no URL given and no `notion-url` in {file}")
    else:
        url = url_or_file
    sync.pull(Session.from_chrome(profile), url, file.resolve(), with_comments)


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
    """Push the file's edits since the pull to the page, as changes to the blocks
    edited. Prints the changes and asks first. Refuses:

    \b
    - a block changed in Notion since the pull;
    - deleting a block that has comment threads;
    - an edit that drops the text a comment thread is anchored to;
    - edits push can't make exactly (tables, images, ...).

    After pushing it checks that no other block changed and that every comment
    thread is still anchored, then rewrites the file as Notion now has it."""
    paused(lambda: push_file(file.resolve(), yes, dry_run, profile), pause)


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
        if path.read_text() != sync.load_snapshot(path).markdown():
            print("Edits since the last pull: pushing", file=sys.stderr)
            push_file(path, False, False, profile)
        else:
            print("No edits since the last pull: pulling", file=sys.stderr)
            url = sync.url_in_frontmatter(path)
            if not url:
                raise NotionError(f"Couldn't pull {file}: it has no notion-url")
            sync.pull(Session.from_chrome(profile), url, path, True)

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
    """Open the page in the browser at the block a line of the file came from. The
    line can be one moved by edits since the last pull, but not one edited."""
    name, _, line = location.rpartition(":")
    if not name or not line.isdigit():
        raise NotionError(
            f"Couldn't open {location}: give a file and line as FILE:LINE"
        )
    path = Path(name).resolve()
    url = sync.url_of_line(sync.load_snapshot(path), path.read_text(), int(line))
    subprocess.run(["open", url], check=True)


def paused(action: Callable[[], None], pause: bool) -> None:
    """Run `action`, and with `pause`, wait for Enter before returning, also after
    an error, which is then printed first."""
    try:
        action()
    except NotionError as e:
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


def push_file(file: Path, yes: bool, dry_run: bool, profile: str | None) -> None:
    session = Session.from_chrome(profile)
    pulled, tree, now, plan = sync.plan_push(session, file)
    if not plan:
        print("nothing to push", file=sys.stderr)
        return
    title = display((tree.page().get("properties") or {}).get("title"))
    if dry_run:
        sync.show_plan(pulled, plan, file)
        return
    if not yes and not confirm(pulled, plan, title, file):
        raise NotionError("not pushed")
    pushed = sync.push(session, file, pulled, tree, now, plan)
    print(
        f"pushed {len(plan.ops)} change(s) to {page_url(pulled.page_id)}",
        file=sys.stderr,
    )
    if pushed.unexpected:
        print("Notion renders the page differently from your file:", file=sys.stderr)
        sync.show_diff(pushed.unexpected)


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
            raise NotionError(
                f"no file {file}; to pull a page, give its URL and a file"
            )
    else:
        sync.pull(Session.from_chrome(profile), url_or_file, file.resolve(), True)
    root, _ = sync.worktree(file.resolve())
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
        raise NotionError("install-browser supports only macOS")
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
                raise NotionError(f"the skill refers to no command {name!r}")
            ctx = cmd.make_context(name, [], parent=root, resilient_parsing=True)
            text = cmd.get_help(ctx)
        return f"```\n{text}\n```"

    template = (files("threads") / "skill.md").read_text()
    return re.sub(r"\{\{help ?(\w*)\}\}", help_of, template)


def main() -> None:
    try:
        app()
    except NotionError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
