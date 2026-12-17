import subprocess
import sys

from notion.cli import skill_text


def test_the_skill_includes_every_commands_help() -> None:
    text = skill_text()
    assert "{{" not in text
    for command in ("show", "pull", "push", "review"):
        assert f"Usage: notion {command} " in text


def test_agent_instructions_prints_the_skill() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "notion.cli", "--agent-instructions"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == skill_text()
