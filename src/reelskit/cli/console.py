from __future__ import annotations

import contextlib
import sys
import warnings
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from reelskit.cli import json_output
from reelskit.cli.columns import width
from reelskit.progress import shown
from reelskit.schema import SpecError
from reelskit.sound.cues import CueWarning

GAP = 2

_noted: list[str] | None = None


def status(ok: bool, message: str) -> str:
    return f"{'[OK]' if ok else '[FAIL]'} {message}"


def _collected(level: json_output.Level, message: str) -> bool:
    """Add a message to the JSON object when the user asked for one."""
    report = json_output.active()
    if report is not None:
        report.add(level, message)
    return report is not None


def error(error: Exception) -> None:
    """Print an error. With ``--json`` every problem of a ``SpecError`` is a message of its own."""
    several = error.problems if isinstance(error, SpecError) else [str(error)]
    for message in several if json_output.active() else [str(error)]:
        failure(message)


def row(ok: bool, name: str, message: str) -> None:
    """Print the result of a check. A failure can hold any text and many lines, so its name decides the code."""
    text = f"{name}: {message}"
    if report := json_output.active():
        report.add("ok" if ok else "fail", text.strip(), None if ok else name)
    else:
        print(status(ok, text))


def success(message: str) -> None:
    if not _collected("ok", message):
        print(status(True, message))


def failure(message: str) -> None:
    if not _collected("fail", message):
        print(status(False, message), file=sys.stderr)


def warning(message: str) -> None:
    if _noted is not None:
        _noted.append(message)
    if not _collected("warn", message):
        print(f"[WARN] {message}", file=sys.stderr)


@contextlib.contextmanager
def cue_warnings() -> Iterator[None]:
    """Print the warnings about cues as messages. The warnings of other packages stay as they are."""
    with warnings.catch_warnings():
        warnings.simplefilter("always", CueWarning)
        others = warnings.showwarning

        def show_warning(
            message: Warning | str,
            category: type[Warning],
            filename: str,
            lineno: int,
            file: TextIO | None = None,
            line: str | None = None,
        ) -> None:
            if issubclass(category, CueWarning):
                warning(str(message))
            else:
                others(message, category, filename, lineno, file, line)

        warnings.showwarning = show_warning
        yield


@contextlib.contextmanager
def noted_warnings() -> Iterator[list[str]]:
    """Also collect the warnings that this block prints. A render prints some of them from its own threads."""
    global _noted
    previous, _noted = _noted, []
    try:
        yield _noted
    finally:
        _noted = previous


def show(text: str, /, **values: object) -> None:
    """Print a table or a list. With ``--json`` its values, when there are any, take the place of the text.

    A text without values becomes a message of its own, also when other text comes right before it.
    """
    report = json_output.active()
    if report is None:
        print(text)
    elif values:
        report.add_data(values)
    else:
        report.add_text(text)


def provide(**values: object) -> None:
    """Give structured values to the ``data`` of ``--json``. Without the option it does nothing."""
    if report := json_output.active():
        report.add_data(values)


@contextlib.contextmanager
def part() -> Iterator[Mapping[str, object]]:
    """Collect what this block provides for ``--json``, for example the values of one film out of many."""
    report = json_output.active()
    with contextlib.nullcontext[Mapping[str, object]]({}) if report is None else report.part() as values:
        yield values


@contextlib.contextmanager
def progress() -> Iterator[None]:
    """Show the progress of a render in this block, but not with ``--json``, where the object is the only output."""
    with contextlib.nullcontext() if json_output.active() else shown():
        yield


def wrote(path: Path) -> None:
    """Name a written file for ``--json`` when no message such as ``saved ...: <path>`` names it."""
    if report := json_output.active():
        report.add_file(str(path))


def confirmed(question: str, nothing: str) -> bool:
    """Ask a question that needs a yes. ``nothing`` tells what did not happen when nobody can answer."""
    answer = None
    if json_output.active() is None:
        try:
            answer = input(f"{question} [y/N] ")
        except EOFError:
            print(flush=True)
    if answer is None:
        raise ValueError(f"{nothing}, because nobody answered the question. Add --yes to skip it")
    return answer.strip().lower() in {"y", "yes"}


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
