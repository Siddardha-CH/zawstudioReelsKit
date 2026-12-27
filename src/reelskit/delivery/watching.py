"""Notices saved changes in a project, so that a command can follow them."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable
from pathlib import Path

from reelskit.delivery.freshness import inputs, project_folders
from reelskit.project.workspace import THEME

POLL_S = 0.25
SETTLE_S = 0.5
LIST_S = 5

type _State = dict[str, tuple[int, int] | None]


class ChangedError(Exception):
    """Raised to leave work that a newer change has made useless."""


def _stamp(path: str) -> tuple[int, int] | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


def _names(folder: str) -> frozenset[str]:
    try:
        return frozenset(os.listdir(folder))
    except OSError:
        return frozenset()


class Watcher:
    """Looks at the files that the film can use, also the shared ones and the theme of the brand.

    ``extra`` names other files of the command, and ``ignored`` its results. Without the second one, a result saved
    inside the project would count as a change.

    Finding the files means reading all code of the film, so between changes it only looks at the times of the
    known files and at the names in the folders of the project. While it waits, it also makes the list again every
    ``LIST_S`` seconds, for a missing file that is saved outside of the project.
    """

    def __init__(self, project: Path, root: Path, extra: Iterable[Path] = (), ignored: Iterable[Path] = ()) -> None:
        self._project, self._root = project, root
        self._extra = (root / THEME, *extra)
        self._ignored = set(map(os.path.abspath, ignored))
        self._list()
        self._known = self._look()

    def _list(self) -> None:
        """Find the files again, and remember their times and the names in the folders."""
        paths = (*inputs(self._project, self._root), *self._extra)
        self._files = set(map(os.path.abspath, paths)) - self._ignored
        self._folders = {os.path.abspath(folder) for folder, _ in project_folders(self._project)}
        self._listed_at = time.monotonic()
        self._times, self._names = self._read()

    def _read(self) -> tuple[_State, dict[str, frozenset[str]]]:
        return {name: _stamp(name) for name in self._files}, {folder: _names(folder) for folder in self._folders}

    def _look(self) -> _State:
        if self._read() != (self._times, self._names):
            self._list()
        return self._times

    def require_unchanged(self) -> None:
        """Raise ``ChangedError`` when a file was saved after the last wait."""
        if self._look() != self._known:
            raise ChangedError

    def wait(self) -> None:
        """Wait for a change, and then until no file has changed for a moment, so that several files count once."""
        while (found := self._look()) == self._known:
            time.sleep(POLL_S)
            if time.monotonic() - self._listed_at >= LIST_S:
                self._list()
        settled = time.monotonic() + SETTLE_S
        while time.monotonic() < settled:
            time.sleep(POLL_S)
            if (newer := self._look()) != found:
                found, settled = newer, time.monotonic() + SETTLE_S
        self._known = found
