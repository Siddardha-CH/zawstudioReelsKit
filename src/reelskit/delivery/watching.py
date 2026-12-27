"""Notices saved changes in a project, so that a command can follow them."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

from reelskit.delivery.freshness import inputs
from reelskit.project.workspace import THEME

POLL_S = 0.25
SETTLE_S = 0.5

type _State = dict[str, tuple[int, int] | None]


class ChangedError(Exception):
    """Raised to leave work that a newer change has made useless."""


def _stamp(path: str) -> tuple[int, int] | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


class Watcher:
    """Looks at the files that the film can use, also the shared ones and the theme of the brand.

    ``extra`` names other files of the command, and ``ignored`` its results. Without the second one, a result saved
    inside the project would count as a change.
    """

    def __init__(self, project: Path, root: Path, extra: Iterable[Path] = (), ignored: Iterable[Path] = ()) -> None:
        self._project, self._root = project, root
        self._extra = (root / THEME, *extra)
        self._ignored = set(map(os.path.abspath, ignored))
        self._known = self._look()

    def _files(self) -> Iterator[str]:
        for path in (*inputs(self._project, self._root), *self._extra):
            if (name := os.path.abspath(path)) not in self._ignored:
                yield name

    def _look(self) -> _State:
        return {name: _stamp(name) for name in self._files()}

    def require_unchanged(self) -> None:
        """Raise ``ChangedError`` when a file was saved after the last wait."""
        if self._look() != self._known:
            raise ChangedError

    def wait(self) -> None:
        """Wait for a change, and then until no file has changed for a moment, so that several files count once."""
        while (found := self._look()) == self._known:
            time.sleep(POLL_S)
        settled = time.monotonic() + SETTLE_S
        while time.monotonic() < settled:
            time.sleep(POLL_S)
            if (newer := self._look()) != found:
                found, settled = newer, time.monotonic() + SETTLE_S
        self._known = found
