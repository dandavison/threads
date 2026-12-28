"""Summaries of a web page: levels, each about half as long as the one before,
written by an agent and kept beside the page's file, which the extension shows by
changing the page."""

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from threads import summary
from threads.browser import Host
from threads.errors import ThreadsError

URL = "https://example.com/article"

# The same page as the extension's test (extension/test/summary.ts).
BLOCKS: list[dict[str, str]] = [
    {"id": "b1", "tag": "h1", "text": "Durable agents"},
    {
        "id": "b2",
        "tag": "p",
        "text": "Agents now run for hours at a time, calling tools and editing files "
        "as they go.",
    },
    {
        "id": "b3",
        "tag": "p",
        "text": "When the process running one crashes, everything it was doing is "
        "lost, and it has to start again from nothing.",
    },
    {"id": "b4", "tag": "h2", "text": "Durable execution"},
    {
        "id": "b5",
        "tag": "p",
        "text": "A durable runtime records each step an agent takes, so that after a "
        "crash it replays the record and carries on from where it stopped.",
    },
    {
        "id": "b6",
        "tag": "p",
        "text": "This is what workflow engines have done for years, and the same "
        "machinery suits agents well, since an agent is a loop of steps.",
    },
]

LEVELS: list[dict[str, Any]] = [
    {
        "prose": {
            "b2": "Agents run for hours, calling tools.",
            "b3": "If the process crashes, its work is lost.",
            "b5": "A durable runtime records each step and replays them after a crash.",
            "b6": None,
        }
    },
    {
        "sections": [
            {
                "heading": "b1",
                "bullets": [
                    {
                        "text": "Agents run for hours and lose their work in a crash.",
                        "blocks": ["b2", "b3"],
                    }
                ],
            },
            {
                "heading": {"text": "Recovery", "before": "b5"},
                "bullets": [
                    {"text": "Durable runtimes replay steps.", "blocks": ["b5", "b6"]}
                ],
            },
        ]
    },
    {
        "sections": [
            {"heading": "b1", "bullets": []},
            {"heading": {"text": "Recovery", "before": "b5"}, "bullets": []},
        ]
    },
]


def test_a_summary_whose_levels_each_halve_the_one_before_is_accepted() -> None:
    summary.check(BLOCKS, LEVELS)


def refused(levels: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ThreadsError, match=message):
        summary.check(BLOCKS, levels)


def test_a_level_that_is_not_about_half_the_one_before_is_refused() -> None:
    levels = copy.deepcopy(LEVELS)
    levels[0]["prose"] = {"b6": None}
    refused(levels, "Level 1 is 74% as long as the page")


def test_a_level_about_a_block_the_page_does_not_have_is_refused() -> None:
    levels = copy.deepcopy(LEVELS)
    levels[1]["sections"][0]["bullets"][0]["blocks"] = ["b9"]
    refused(levels, "Level 2 is about b9, which the page doesn't have")


def test_a_section_under_a_block_that_is_not_a_heading_is_refused() -> None:
    levels = copy.deepcopy(LEVELS)
    levels[2]["sections"][0]["heading"] = "b2"
    refused(levels, "Level 3 has a section under b2, which isn't a heading")


def test_a_last_level_that_is_not_only_headings_is_refused() -> None:
    refused(LEVELS[:2], "The last level must be only headings")


def test_prose_after_bullets_is_refused() -> None:
    levels = [LEVELS[1], {"prose": {"b2": None}}, LEVELS[2]]
    refused(levels, "Level 2 is prose after a level of bullets")


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def test_a_page_with_no_summary_has_none(host: Host) -> None:
    response = host.handle({"type": "summary", "url": URL, "blocks": BLOCKS})
    assert response == {"levels": None}


def test_a_summary_is_made_by_an_agent_and_cached(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    def agent(prompt: str, cwd: Path) -> str:
        prompts.append(prompt)
        return f"```json\n{json.dumps({'levels': LEVELS})}\n```"

    monkeypatch.setattr(summary, "run_agent", agent)
    request = {"url": URL, "blocks": BLOCKS}

    made = host.handle({"type": "summarize", **request})

    assert made == {"levels": LEVELS}
    [prompt] = prompts
    assert "b3 p: When the process running one crashes" in prompt
    assert prompt.startswith("# Summarizing a web page in levels")
    assert host.handle({"type": "summary", **request}) == {"levels": LEVELS}


def test_a_summary_of_the_page_as_it_was_is_not_shown(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        summary, "run_agent", lambda prompt, cwd: json.dumps({"levels": LEVELS})
    )
    host.handle({"type": "summarize", "url": URL, "blocks": BLOCKS})
    changed = [*BLOCKS[:5], {**BLOCKS[5], "text": "Something else entirely."}]

    response = host.handle({"type": "summary", "url": URL, "blocks": changed})

    assert response == {"levels": None}


def test_an_agent_is_told_what_was_wrong_with_its_summary_and_tries_again(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = [json.dumps({"levels": LEVELS[:2]}), json.dumps({"levels": LEVELS})]
    prompts: list[str] = []

    def agent(prompt: str, cwd: Path) -> str:
        prompts.append(prompt)
        return answers.pop(0)

    monkeypatch.setattr(summary, "run_agent", agent)

    made = host.handle({"type": "summarize", "url": URL, "blocks": BLOCKS})

    assert made == {"levels": LEVELS}
    assert "The last level must be only headings" in prompts[1]


def test_an_agent_that_never_writes_a_good_summary_is_refused(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(summary, "run_agent", lambda prompt, cwd: "Sorry, no.")
    with pytest.raises(ThreadsError, match="The agent didn't write a summary"):
        host.handle({"type": "summarize", "url": URL, "blocks": BLOCKS})


def test_an_agent_that_fails_is_reported_in_one_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    traceback = (
        'Traceback (most recent call last):\n  File "x.py", line 1\n'
        "OSError: [Errno 7] Argument list too long: 'claude'\n"
    )
    monkeypatch.setattr(
        summary.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, "", traceback),
    )
    with pytest.raises(ThreadsError) as e:
        summary.run_agent("Summarize", tmp_path)
    assert str(e.value) == (
        "The agent failed: OSError: [Errno 7] Argument list too long: 'claude'"
    )
