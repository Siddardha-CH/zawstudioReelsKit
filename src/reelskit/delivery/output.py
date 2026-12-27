from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from reelskit.work_folder import work_folder

PATIENCE_S = 3.0
RETRY_S = 0.05


def _patiently(action: Callable[[], object]) -> None:
    """Repeat an action that Windows refuses while a stopped ffmpeg or a virus scanner still holds the file."""
    deadline = time.monotonic() + PATIENCE_S
    while True:
        try:
            action()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(RETRY_S)


def _refusal(film: Path) -> PermissionError:
    advice = "close the program that has it open, remove its write protection or choose another --out"
    return PermissionError(f"cannot replace {film}: {advice}")


def require_replaceable(film: Path) -> None:
    """Refuse a protected or open film before a long render. Renaming a file to itself changes nothing."""
    if not os.access(film, os.W_OK):
        raise _refusal(film)
    try:
        _patiently(lambda: film.rename(film))
    except PermissionError as error:
        raise _refusal(film) from error


def require_unused(out: Path, files: Iterable[Path]) -> None:
    """Refuse to replace a file that the film itself uses, for example the only copy of a recording."""
    for file in files:
        if out.exists() and file.exists() and out.samefile(file):
            raise ValueError(f"the film uses {out}, and the render would replace it. Choose another --out")


@contextmanager
def replacing(out: Path) -> Iterator[Path]:
    """Yield a file in a hidden folder next to ``out`` and move it over ``out`` only when the work ends well."""
    film = out.resolve()
    film.parent.mkdir(parents=True, exist_ok=True)
    if film.exists():
        require_replaceable(film)
    with work_folder(".reels-", film.parent) as folder:
        unfinished = folder / film.name
        yield unfinished
        try:
            _patiently(lambda: unfinished.replace(film))
        except PermissionError as error:
            raise _refusal(film) from error
