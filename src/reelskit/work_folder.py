"""Temporary folders of the commands.

Every command removes its folder at the end. A command that is ended by force cannot do that, so each folder holds a
marker file with a lock on it. The system frees the lock when the command ends in any way, and ``reels clean`` finds
the folder by the marker.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from reelskit.file_lock import lock

MARKER = ".reels-work-folder"
PREFIX = "reels-"
REMOVE_ATTEMPTS = 30
RETRY_S = 0.1
LONGEST_MARKER = 2000

if sys.platform == "win32":

    def _is_own(folder: Path) -> bool:
        return True

else:

    def _is_own(folder: Path) -> bool:
        """Leave the folders of other users alone: in a shared temp folder they can put a link in place of their own."""
        return folder.lstat().st_uid == os.getuid()


class State(StrEnum):
    STOPPED = "stopped"
    IN_USE = "in use"
    OTHER_COMPUTER = "other computer"
    NO_MARKER = "no marker"


def _this_computer() -> bytes:
    """Name the computer and its system, because Windows and the Linux inside it share a name but not their locks."""
    return f"{socket.gethostname()} ({sys.platform})".encode(errors="replace")


def _text(folder: Path) -> bytes:
    """Name the folder in its marker, so a folder that somebody renamed to keep it is no longer a temporary one.

    The name of the computer follows. Later versions look for the same text, so it must not change.
    """
    return f"{folder.name} is a temporary folder of reels, and `reels clean --yes` deletes it on the computer ".encode()


@contextlib.contextmanager
def shielded() -> Iterator[None]:
    """Hold Ctrl+C back until the block ends, so that pressing it again cannot break a cleanup that has begun."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    held: list[int] = []
    previous = signal.signal(signal.SIGINT, lambda number, _: held.append(number))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous or signal.SIG_DFL)
    if held:
        signal.raise_signal(signal.SIGINT)


@contextlib.contextmanager
def _marked(folder: Path) -> Iterator[None]:
    """Keep a locked marker in the folder. It gets its text after the lock, so an unlocked marker is never a new one.

    A disk without locks gives an empty marker, and then the folder is never deleted.
    """
    with (folder / MARKER).open("xb", buffering=0) as marker:
        with contextlib.suppress(OSError):
            lock(marker.fileno())
            marker.write(_text(folder) + _this_computer() + b"\n")
        yield


def _create(prefix: str, parent: Path | None) -> Path:
    """Create a folder that only this user can read, or one with the usual rights of ``parent`` for its results."""
    if parent is None:
        return Path(tempfile.mkdtemp(prefix=prefix))
    folder = parent / f"{prefix}{uuid4().hex[:8]}"
    folder.mkdir()
    return folder


def is_link(path: Path) -> bool:
    """Tell if a path only points to another place. Python counts a junction of Windows as a folder, not as a link."""
    return path.is_symlink() or path.is_junction()


def remove(folder: Path) -> None:
    """Delete the folder and its marker last, so that ``reels clean`` still knows a folder that is not empty yet."""
    for item in list(folder.iterdir()):
        if item.name == MARKER:
            continue
        if item.is_dir() and not is_link(item):
            shutil.rmtree(item)
        else:
            item.unlink(missing_ok=True)
    (folder / MARKER).unlink(missing_ok=True)
    folder.rmdir()


def _remove_patiently(folder: Path) -> None:
    """Try for a moment. A file that cannot be removed must not replace the reason of a failure.

    An ffmpeg that was started through a launcher can hold its file for a moment after the launcher has ended.
    """
    for _ in range(REMOVE_ATTEMPTS):
        with contextlib.suppress(OSError):
            remove(folder)
        if not folder.exists():
            return
        time.sleep(RETRY_S)


@contextlib.contextmanager
def work_folder(prefix: str = PREFIX, parent: Path | None = None) -> Iterator[Path]:
    """Yield a new temporary folder, in ``parent`` or in the temp folder of the system, and remove it at the end.

    Ctrl+C waits until the name of the new folder is known, because nothing could remove the folder without it.
    """
    folder: Path | None = None
    try:
        with shielded():
            folder = _create(prefix, parent)
        with _marked(folder):
            yield folder
    finally:
        if folder is not None:
            with shielded():
                _remove_patiently(folder)


def state(folder: Path) -> State:
    """Tell if a command still uses the folder. Only an unlocked marker with the name of the folder means stopped.

    A shared or synchronized folder can come from another computer, and nobody here can see the lock of that one.
    """
    marker = folder / MARKER
    try:
        if is_link(folder) or is_link(marker) or not marker.is_file() or not _is_own(folder):
            return State.NO_MARKER
        with marker.open("r+b", buffering=0) as file:
            computer = re.fullmatch(re.escape(_text(folder)) + rb"(.+)\n", file.read(LONGEST_MARKER))
            if computer is None:
                return State.NO_MARKER
            if computer[1] != _this_computer():
                return State.OTHER_COMPUTER
            try:
                lock(file.fileno())
            except OSError:
                return State.IN_USE
    except OSError:
        return State.NO_MARKER
    return State.STOPPED
