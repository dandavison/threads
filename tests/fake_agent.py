"""An ACP agent for the tests, that logs what it is sent to `$FAKE_LOG`. `$FAKE` is what it does."""

import json
import os
import sys

DOES = os.environ.get("FAKE", "")


def say(**body: object) -> None:
    print(json.dumps({"jsonrpc": "2.0", **body}), flush=True)


def update(**body: object) -> None:
    say(method="session/update", params={"update": body})


def text(words: str, message: str) -> None:
    content = {"type": "text", "text": words}
    update(sessionUpdate="agent_message_chunk", messageId=message, content=content)


for line in sys.stdin:
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(line)
    got = json.loads(line)
    match got.get("method"):
        case "initialize":
            if DOES == "crash":
                sys.exit("Error: fake-agent isn't installed")
            say(
                id=1,
                result={"agentCapabilities": {"sessionCapabilities": {"resume": {}}}},
            )
        case "session/new":
            say(id=got["id"], result={"sessionId": "made"})
        case "session/resume" if DOES == "refuse":
            why = "its session is waiting for you. Answer it there"
            say(id=got["id"], error={"code": -32000, "message": why})
        case "session/resume":
            meta = {"_meta": {"delta-tui/open": True}} if DOES == "open" else {}
            say(id=got["id"], result=meta)
        case "session/prompt":
            text("I'll look.", "a")
            update(sessionUpdate="tool_call", title="Read a page")
            if DOES == "ask":
                option = {"optionId": "no", "kind": "reject_once"}
                asked = {"toolCall": {"title": "rm x"}, "options": [option]}
                say(id=99, method="session/request_permission", params=asked)
                assert (
                    json.loads(sys.stdin.readline())["result"]["outcome"]["optionId"]
                    == "no"
                )
            text("It is ", "b")
            text("**fine**.", "b")
            say(id=got["id"], result={"stopReason": "end_turn"})
