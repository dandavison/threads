import sys
from typing import NoReturn


class ThreadsError(Exception):
    """An error to show the person, who can do something about it."""


def die(msg: str) -> NoReturn:
    raise ThreadsError(msg)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)
