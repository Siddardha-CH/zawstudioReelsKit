from __future__ import annotations

import sys
from collections.abc import Sequence

from reelskit.cli.columns import width

GAP = 2


def status(ok: bool, message: str) -> str:
    return f"{'[OK]' if ok else '[FAIL]'} {message}"


def success(message: str) -> None:
    print(status(True, message))


def failure(message: str) -> None:
    print(status(False, message), file=sys.stderr)


def warning(message: str) -> None:
    print(f"[WARN] {message}", file=sys.stderr)


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [max(map(width, column)) for column in zip(headers, *rows, strict=True)]
    lines = [headers, ["-" * size for size in widths], *rows]
    return "\n".join(
        "".join(cell + " " * (size - width(cell) + GAP) for cell, size in zip(line, widths, strict=True)).rstrip()
        for line in lines
    )


def report(problems: Sequence[str], summary: str) -> int:
    """Print the problems, or the summary when there are none, and return the exit code."""
    for problem in problems:
        failure(problem)
    if not problems:
        success(summary)
    return 1 if problems else 0
