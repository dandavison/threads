"""Asking before a push. Separate so that it can be replaced."""

import sys
from pathlib import Path

from threads.notion.plan import Plan
from threads.notion.render import Document
from threads.notion.sync import show_plan


def confirm(pulled: Document, plan: Plan, title: str, file: Path) -> bool:
    show_plan(pulled, plan, file)
    if not sys.stdin.isatty():
        print(
            "not asking: stdin is not a terminal; pass --yes to push", file=sys.stderr
        )
        return False
    answer = input(f"Push {len(plan.ops)} change(s) to Notion page {title!r}? [y/N] ")
    return answer.strip().lower() == "y"
