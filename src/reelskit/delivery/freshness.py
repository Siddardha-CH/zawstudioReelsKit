"""Tells whether a finished film still shows the current project."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote

from reelskit.delivery.loop_preview import is_loop_preview
from reelskit.project import beats
from reelskit.project.used_assets import CODE_TYPES, linked_files

RESULTS = "out"
HIDDEN = (".", "~$")
CREATED_BY_PROGRAMS = frozenset({"__pycache__", "node_modules", "desktop.ini", "thumbs.db"})
RENAMED_WITHIN_NS = 60 * 10**9


def _is_ignored(name: str) -> bool:
    return name.startswith(HIDDEN) or name.lower() in CREATED_BY_PROGRAMS


def _leads_back(folder: Path, project: Path) -> bool:
    """Tell whether a linked folder holds the link itself, because following it would find the same files again."""
    if not (folder.is_symlink() or folder.is_junction()):
        return False
    target = folder.resolve()
    return any(parent.resolve().is_relative_to(target) for parent in folder.parents if parent.is_relative_to(project))


def project_folders(project: Path, closed: list[Path] | None = None) -> Iterator[tuple[Path, list[str]]]:
    """Yield the folders that can hold files of the project, each with the names of its files.

    A linked folder counts like any other one. A folder that cannot be opened is added to ``closed``.
    """
    closed = [] if closed is None else closed
    walk = project.walk(on_error=lambda error: closed.append(Path(error.filename)), follow_symlinks=True)
    for folder, folders, names in walk:
        folders[:] = [
            name
            for name in folders
            if not (_is_ignored(name) or (folder == project and name == RESULTS) or _leads_back(folder / name, project))
        ]
        yield folder, names


def project_files(project: Path) -> Iterator[Path]:
    """Yield the files of the project without its results, hidden files and files that programs create again.

    A folder that cannot be opened stands for its files. A preview from `reels loop` can also be saved next to a clip,
    and it is a result too.
    """
    closed: list[Path] = []
    for folder, names in project_folders(project, closed):
        files = (folder / name for name in names if not _is_ignored(name))
        yield from (file for file in files if not is_loop_preview(file))
    yield from closed


def _text(path: Path) -> str:
    with suppress(OSError):
        return path.read_text(encoding="utf-8", errors="replace")
    return ""


def _is_named(path: Path, text: str) -> bool:
    return path.name in text or quote(path.name) in text


def inputs(project: Path, root: Path) -> Iterator[Path]:
    """Yield the files that a film can use: all in the folders of its project, and the linked ones elsewhere.

    Next to the folders there are also notes and results, so there only code counts, and files that the code names.
    The beats count only when the code names them too, because ``reels beats`` saves them for every film.
    """
    files = list(project_files(project))
    code = {path for path in files if path.suffix.lower() in CODE_TYPES}
    text = "\n".join(map(_text, code))
    extra = {beats.path_of(project), *(path for path in files if path.parent == project and path not in code)}
    yield from (path for path in files if path not in extra or _is_named(path, text))
    home = os.path.abspath(project)
    yield from (path for path in linked_files(code, root) if not path.is_relative_to(home))


def changed_file(files: Iterable[Path], film: Path) -> Path | None:
    """Return the newest file that changed after the film was rendered, or None when the film is up to date.

    A file that replaces another one can bring an older date along. So the moment counts too when it came to its place,
    which Windows stores as the creation. It says nothing when the film was copied with its project after the render.
    """
    rendered = film.stat()
    copied = rendered.st_ctime_ns - rendered.st_mtime_ns > RENAMED_WITHIN_NS
    changes: dict[Path, int] = {}
    for path in files:
        with suppress(OSError):
            times = path.stat()
            changes[path] = times.st_mtime_ns if copied else max(times.st_mtime_ns, times.st_ctime_ns)
    newest = max(changes, key=changes.__getitem__, default=None)
    return newest if newest is not None and changes[newest] > rendered.st_mtime_ns else None


def changed_input(project: Path, film: Path, root: Path) -> Path | None:
    """Return the newest file that the film can use and that changed after its render, or None."""
    return changed_file(inputs(project, root), film)
