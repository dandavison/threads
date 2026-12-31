"""Command-line interface for threads."""

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Annotated, Any

import typer
import typer.core

from threads import agents, browser, listeners
from threads.errors import ThreadsError
from threads.store import Store

SKILL = Path(__file__).with_name("skill.md")
POLL_SECONDS = 0.2

app = typer.Typer(
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 88},
    no_args_is_help=True,
    help=(
        "Comment threads on any web page in Chrome, answered by an AI agent.\n\n"
        "Run `threads listen [url]` in the background so comments from Chrome "
        "are delivered to you, then answer with `threads progress` and `threads reply`."
    ),
)

Agent = Annotated[
    str | None,
    typer.Option("--agent", help="name of the agent (shown in the Chrome side panel)"),
]


def skill_text() -> str:
    """The agent skill, with each `{{help ...}}` filled from the CLI's own help."""
    root = typer.main.get_command(app)

    def render(match: re.Match[str]) -> str:
        name = match.group(1)
        assert isinstance(root, typer.core.TyperGroup)
        cmd = root.commands[name] if name else root
        with typer.Context(
            cmd, info_name=f"threads {name}" if name else "threads"
        ) as ctx:
            text = cmd.get_help(ctx)
        return f"```\n{text.rstrip()}\n```"

    return re.sub(r"\{\{help(?: (\S+))?\}\}", render, SKILL.read_text())


def print_agent_instructions(value: bool) -> None:
    if value:
        sys.stdout.write(skill_text())
        raise typer.Exit()


@app.callback()
def options(
    agent_instructions: Annotated[
        bool,
        typer.Option(
            "--agent-instructions",
            callback=print_agent_instructions,
            is_eager=True,
            help="Print the skill for agents using these commands, and exit.",
        ),
    ] = False,
) -> None:
    pass


def format_thread_for_agent(thread: dict[str, Any]) -> str:
    """Format a claimed thread with its page context for an agent reading stdout."""
    ctx = thread["context"]
    lines = [
        f"New comment on thread {thread['id']}",
        f"Page: {thread['pageUrl']}",
    ]
    if thread["pageTitle"] and thread["pageTitle"] != thread["pageUrl"]:
        lines.append(f"Title: {thread['pageTitle']}")
    if thread["lineText"]:
        lines.append(f"Quoted: {thread['lineText']}")
    if selection := ctx.get("selection"):
        lines.append(f"Selected: {selection}")
    if selector := ctx.get("selector"):
        lines.append(f"Element: {selector}")
    if ancestors := ctx.get("ancestors"):
        lines.append(f"Within: {' < '.join(map(str, ancestors))}")
    if image_path := ctx.get("image_path"):
        lines.append(f"Image file: {image_path}")
    if image_url := ctx.get("image_url"):
        lines.append(f"Image URL: {image_url}")
    if html := ctx.get("html"):
        lines += ["", "HTML:", html]
    lines += ["", "Comments:"]
    for c in thread["comments"]:
        if c["unfinished"]:
            continue
        who = c["agent"] or c["author"]
        lines.append(f"- {who} ({c['createdAt']}): {c['body']}")
    lines += [
        "",
        f"Reply with: threads reply {thread['id']} --agent <your-name>",
        f"Progress:   threads progress {thread['id']} --agent <your-name>",
    ]
    return "\n".join(lines) + "\n"


def read_body(body: str | None) -> str:
    if body is not None:
        return body
    if sys.stdin.isatty():
        raise ThreadsError("Pass the message as an argument or on stdin")
    text = sys.stdin.read().strip()
    if not text:
        raise ThreadsError("Empty message")
    return text


@app.command()
def listen(
    url: Annotated[
        str | None,
        typer.Argument(help="the page URL to listen to, or omit to listen to any page"),
    ] = None,
    agent: Agent = None,
) -> None:
    """Wait for a comment from Chrome (on `url`, or on any page if omitted),
    print the thread and page context, and exit."""
    store = Store()
    session = agents.current_session()
    with listeners.register(store.state_dir, url, agent, Path.cwd(), session):
        while True:
            thread = store.claim_next(url=url, agent=agent, session=session)
            if thread is not None:
                sys.stdout.write(format_thread_for_agent(thread))
                return
            time.sleep(POLL_SECONDS)


@app.command()
def progress(
    thread_id: Annotated[str, typer.Argument(help="the thread id")],
    body: Annotated[
        str | None, typer.Argument(help="status update (or read from stdin)")
    ] = None,
    agent: Agent = None,
) -> None:
    """Post an in-progress update on a thread (replaces any earlier progress)."""
    Store().progress(thread_id, read_body(body), agent or "agent")


@app.command()
def reply(
    thread_id: Annotated[str, typer.Argument(help="the thread id")],
    body: Annotated[
        str | None, typer.Argument(help="reply body in Markdown (or read from stdin)")
    ] = None,
    agent: Agent = None,
) -> None:
    """Post a reply to a thread and mark it answered."""
    Store().reply(thread_id, read_body(body), agent or "agent")


@app.command()
def show(
    url: Annotated[
        str | None, typer.Argument(help="show threads for this page URL, or all pages")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="output as JSON")] = False,
) -> None:
    """Show comment threads stored by threads."""
    threads = Store().all_threads(url)
    if as_json:
        print(json.dumps({"threads": threads}, indent=2))
        return
    if not threads:
        print("No threads.")
        return
    for t in threads:
        print(f"{t['id']}  {t['pageUrl']}  {t['lineText']}")
        for c in t["comments"]:
            who = c["agent"] or c["author"]
            tag = " [working]" if c["unfinished"] else ""
            first = c["body"].splitlines()[0] if c["body"] else ""
            print(f"  {who}{tag}: {first}")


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
                "description": "threads: comment threads on any web page",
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
def send(
    thread_id: Annotated[str, typer.Argument()],
    cwd: Annotated[str, typer.Option("--cwd")] = "",
) -> None:
    """Send a thread to its agent session and post the answer, for the native host."""
    agents.send(Store(), thread_id, cwd or None)


@app.command(
    hidden=True,
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)
def native_host() -> None:
    """Speak Chrome's native messaging protocol on stdio for the extension."""
    browser.serve(browser.Host(), sys.stdin.buffer, sys.stdout.buffer)


def main() -> None:
    try:
        app()
    except ThreadsError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
