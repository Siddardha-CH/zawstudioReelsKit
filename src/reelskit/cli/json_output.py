"""The ``--json`` option: one JSON object on standard output instead of text, for every command."""

from __future__ import annotations

import argparse
import contextlib
import inspect
import io
import json
import math
import os
import re
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import datetime
from typing import Any, Literal, NoReturn

from reelskit.cli import codes
from reelskit.progress import leave_closed_pipe

type Level = Literal["ok", "warn", "fail", "note"]

OPTION = "--json"
MARKS: dict[str, Level] = {"[OK]": "ok", "[WARN]": "warn", "[FAIL]": "fail", "[--]": "note", "Note:": "note"}
_MARK = f"(?:{'|'.join(map(re.escape, MARKS))}) "
_MARKED_TEXT = rf"(?P<mark>{_MARK})(?P<text>.*(?:\n[ \t]+\S.*)*)"
_OTHER_TEXT = rf"(?!{_MARK}).+(?:\n(?!{_MARK}).+)*"
_PRINTED = re.compile(f"^(?:{_MARKED_TEXT}|{_OTHER_TEXT})", re.MULTILINE)


def _plain(value: object) -> object:
    """Turn a value into one that JSON can hold. Silence measures minus infinity, which becomes null."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return {item.name: _plain(getattr(value, item.name)) for item in fields(value)}
    return str(value)


class Report:
    """Collects what one command says, also the text that it prints without the functions of ``console``."""

    def __init__(self) -> None:
        self._bytes = io.BytesIO()
        self._read = 0
        self._lock = threading.Lock()
        self._messages: list[dict[str, str]] = []
        self._files: list[str] = []
        self._data: dict[str, object] = {}
        self.printed = io.TextIOWrapper(self._bytes, "utf-8", errors="replace", newline="\n", write_through=True)

    def add(self, level: Level, text: str, name: str | None = None) -> None:
        """Add one message. With the name of a check, the rest of the text does not decide the code."""
        with self._lock:
            self._take_printed()
            self._add(level, text, name)

    def add_text(self, text: str) -> None:
        """Add text that has no level, apart from the text that was printed before it."""
        with self._lock:
            self._take_printed()
            self._split(text)

    def add_file(self, path: str) -> None:
        if path not in self._files:
            self._files.append(path)

    def add_data(self, values: Mapping[str, object]) -> None:
        self._data |= values

    @contextlib.contextmanager
    def part(self) -> Iterator[Mapping[str, object]]:
        """Collect the values of one part of a command. They do not reach the values of the whole command."""
        whole, self._data = self._data, {}
        try:
            yield self._data
        finally:
            self._data = whole

    def as_json(self, ok: bool) -> str:
        with self._lock:
            self._take_printed(finished=True)
        content = {"ok": ok, "messages": self._messages, "files": self._files, "data": _plain(self._data)}
        return json.dumps(content, indent=2)

    def _add(self, level: Level, text: str, name: str | None = None) -> None:
        """Keep a message. Only success names a file that is there, and ``score.py`` can print any other line."""
        code, file = codes.identify(text if name is None else f"{name}: ")
        self._messages.append({"level": level, "code": code, "text": text})
        if file is not None and level == "ok":
            self.add_file(file)

    def _take_printed(self, finished: bool = False) -> None:
        """Turn printed text into messages. A line without its end waits for the rest of it."""
        content = self._bytes.getvalue()[self._read :]
        length = len(content) if finished else content.rfind(b"\n") + 1
        self._read += length
        self._split(content[:length].decode("utf-8"))

    def _split(self, printed: str) -> None:
        for found in _PRINTED.finditer(printed):
            mark = (found["mark"] or "").strip()
            if text := inspect.cleandoc(found["text"] if mark else found[0]):
                self._add(MARKS.get(mark, "note"), text)


_active: Report | None = None


def active() -> Report | None:
    """Return the report of the running command, or None when it prints text."""
    return _active


class Parser(argparse.ArgumentParser):
    """Gives ``--json`` to every command and puts help and wrong arguments into the report."""

    def __init__(self, *args: Any, **options: Any) -> None:
        super().__init__(*args, **options)
        self.add_argument(OPTION, action="store_true", help="print one JSON object instead of text")

    def print_help(self, file: Any = None) -> None:
        if _active is None:
            super().print_help(file)
        else:
            self.color = False
            _active.add("note", self.format_help().strip())

    def error(self, message: str) -> NoReturn:
        if _active is None:
            super().error(message)
        _active.add("fail", message)
        self.exit(2)


def take_option(arguments: Sequence[str]) -> tuple[bool, list[str]]:
    """Look for the option, also shortened, and return the other arguments. After ``--`` it is a name, not an option.

    ``--json=true`` stays among them, so its error is about this argument, but the error is printed as JSON.
    """
    end = arguments.index("--") if "--" in arguments else len(arguments)
    names = [argument.partition("=")[0] for argument in arguments[:end]]
    found = [len(name) > 2 and OPTION.startswith(name) for name in names]
    others = [text for text, chosen in zip(arguments[:end], found, strict=True) if not chosen or "=" in text]
    return any(found), [*others, *arguments[end:]]


def _divert_output() -> int | None:
    """Point the standard output of this process to standard error and return a copy of the real one."""
    with contextlib.suppress(OSError):
        if sys.stdout.fileno() == 1:
            real = os.dup(1)
            os.dup2(2, 1)
            return real
    return None


@contextlib.contextmanager
def _programs_print_to_stderr() -> Iterator[None]:
    """Keep the object whole when a started program writes to the standard output that it got from this process."""
    stream, real = sys.stdout, _divert_output()
    try:
        yield
    finally:
        if real is not None:
            stream.flush()
            os.dup2(real, 1)
            os.close(real)


def _exit_code(command: Callable[[], int], report: Report) -> int:
    """Run a command and turn every way to end into an exit code. An unexpected error keeps its traceback."""
    try:
        return command()
    except KeyboardInterrupt:
        report.add("warn", "stopped by the user")
        return 130
    except SystemExit as end:
        if end.code is None or isinstance(end.code, int):
            return end.code or 0
        report.add("fail", str(end.code))
    except Exception as error:
        traceback.print_exc()
        report.add("fail", f"unexpected error: {type(error).__name__}: {error}")
    return 1


def _print_object(text: str) -> None:
    """Print the object. A reader may close the pipe early, which is no error."""
    try:
        print(text, flush=True)
    except OSError as error:
        if not leave_closed_pipe(sys.stdout, error):
            raise


def print_json(command: Callable[[], int]) -> int:
    """Run a command and print one JSON object about it, whatever the command does."""
    global _active
    _active = report = Report()
    try:
        with _programs_print_to_stderr(), contextlib.redirect_stdout(report.printed):
            code = _exit_code(command, report)
    finally:
        _active = None
    _print_object(report.as_json(ok=code == 0))
    return code
