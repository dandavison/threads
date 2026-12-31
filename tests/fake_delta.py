"""A stand-in for delta, for the tests: `delta tui sessions` lists `$FAKE_SESSIONS`, and `delta tui
send` logs what it is given to `$FAKE_LOG` and answers, or fails with `$FAKE_FAILS`."""

import json
import os
import sys


def say(**event: str) -> None:
    print(json.dumps(event), flush=True)


match sys.argv[2:]:
    case ["sessions"]:
        print(os.environ.get("FAKE_SESSIONS", ""))
    case ["sessions", "--current"]:
        current = os.environ.get("FAKE_CURRENT")
        sys.exit(1) if current is None else print(current)
    case ["send", agent, *session]:
        sent = {
            "agent": agent,
            "session": session[1] if session else None,
            "message": sys.stdin.read(),
            "cwd": os.getcwd(),
        }
        with open(os.environ["FAKE_LOG"], "a") as log:
            log.write(json.dumps(sent) + "\n")
        if agent != "bot":
            sys.exit(
                f"Error: Couldn't ask {agent}: it isn't an agent in delta's config"
            )
        if why := os.environ.get("FAKE_FAILS"):
            say(type="failed", body=why)
            sys.exit(1)
        say(type="waiting")
        say(type="session", session=sent["session"] or "made")
        say(type="progress", body="I'll look.")
        say(type="reply", body="It is **fine**.")
