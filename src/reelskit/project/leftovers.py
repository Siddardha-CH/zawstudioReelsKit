"""Finds the folders that stopped commands left behind, and adds up what the projects keep next to them."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from reelskit.delivery.freshness import RESULTS
from reelskit.delivery.loop_preview import is_loop_preview
from reelskit.delivery.preview_image import FORMATS
from reelskit.motion.access import CACHE
from reelskit.project import workspace
from reelskit.project.overview import is_project
from reelskit.project.results import project_name, results_folder
from reelskit.work_folder import MARKER, PREFIX, State, is_link, remove, state

FLASHING = "-flashing"
PREVIEWS = tuple(f".preview{ending}" for ending in (".mp4", *(kind.endings[0] for kind in FORMATS.values())))
_SHEET = re.compile(r"frames(\.\d+x\d+)?(\.\w+[-.].+)?\.png|wave\.png")


@dataclass(frozen=True, slots=True)
class Item:
    """A file or a whole folder. ``changed_at`` is the last change of anything in it."""

    path: Path
    bytes: int
    changed_at: datetime


@dataclass(frozen=True, slots=True)
class Leftover(Item):
    """A temporary folder. Only one with the state ``stopped`` can be deleted."""

    state: State


@dataclass(frozen=True, slots=True)
class Kept:
    """What a project holds. ``reels clean`` only shows it."""

    name: str
    folder: Path
    sources_bytes: int
    results_bytes: int
    previews: tuple[Item, ...]


@dataclass(frozen=True, slots=True)
class Found:
    leftovers: tuple[Leftover, ...]
    projects: tuple[Kept, ...]
    assets: Item | None


def _tree(top: Path) -> Iterator[tuple[Path, list[str], list[str]]]:
    """Walk through a folder without its links. ``os.walk`` follows junctions of Windows, and one can be a circle."""
    for name, folders, files in os.walk(top):
        here = Path(name)
        folders[:] = [folder for folder in folders if not is_link(here / folder)]
        yield here, folders, files


class _Scale:
    """Adds up sizes. A saved version is often a second name of the film, and both together take the space of one."""

    def __init__(self) -> None:
        self._counted: set[tuple[int, int]] = set()

    def _size(self, info: os.stat_result) -> int:
        name = info.st_dev, info.st_ino
        if info.st_nlink > 1 and name in self._counted:
            return 0
        self._counted.add(name)
        return info.st_size

    def weigh(self, path: Path) -> Item:
        """Measure a file or a folder. What a running command deletes meanwhile, or nobody may read, is left out."""
        size, newest = 0, 0.0
        inside = (folder / name for folder, _, names in _tree(path) for name in names)
        for file in (path, *inside):
            with suppress(OSError):
                info = file.lstat()
                newest = max(newest, info.st_mtime)
                size += 0 if file.is_dir() else self._size(info)
        return Item(path, size, datetime.fromtimestamp(newest, UTC))


def _is_work_folder(folder: Path) -> bool:
    """Recognize a folder by its marker, or by its name when an older version or a stop at the start left no marker."""
    in_cache = folder.parent.parent.name == CACHE and folder.name.startswith(PREFIX)
    return in_cache or folder.name.startswith(f".{PREFIX}") or os.path.lexists(folder / MARKER)


def _in_temp() -> Iterator[Path]:
    found = Path(tempfile.gettempdir()).glob(f"{PREFIX}*")
    yield from (folder for folder in found if folder.is_dir() and not is_link(folder))


def _in_folder(folder: Path) -> Iterator[Path]:
    """Look into a folder where a film was saved with ``--out``, or take the temporary folder itself."""
    if not folder.is_dir():
        raise FileNotFoundError(f"no such folder: {folder}")
    yield from (item for item in (folder, *folder.iterdir()) if item.is_dir() and _is_work_folder(item))


def _is_flashing(folder: Path) -> bool:
    """Recognize the folder of `reels flashing`. It has the full name of a film that lies next to it."""
    film = folder.name.removesuffix(FLASHING)
    return film != folder.name and folder.with_name(film).is_file()


def _walk(top: Path, work_folders: list[Path]) -> Iterator[Path]:
    """Yield the files of a project and each folder with pictures of flashing. Temporary folders go to the list."""
    for here, folders, files in _tree(top):
        found = [folder for folder in folders if _is_work_folder(here / folder)]
        pictures = [folder for folder in folders if _is_flashing(here / folder)]
        work_folders += [here / folder for folder in found]
        folders[:] = [folder for folder in folders if folder not in {*found, *pictures}]
        yield from (here / item for item in (*files, *pictures))


def _is_preview(path: Path) -> bool:
    """Recognize the exact names that commands write. A person can still have given one of them to an own file."""
    by_name = path.name.endswith(PREVIEWS) or _SHEET.fullmatch(path.name) is not None
    return by_name or is_loop_preview(path) or _is_flashing(path)


def _own_results(project: Path) -> Path:
    """Return the folder with the results. When it cannot be the one of this project, only the project is searched."""
    try:
        return results_folder(project)
    except ValueError:
        return project / RESULTS


def _read_project(project: Path, scale: _Scale, work_folders: list[Path]) -> Kept:
    results = _own_results(project)
    tops = [project] if results.is_relative_to(project) else [project, results]
    sizes = {"sources": 0, "results": 0}
    previews = []
    for path in (path for top in tops for path in _walk(top, work_folders)):
        item, is_result = scale.weigh(path), path.is_relative_to(results)
        if is_result and _is_preview(path):
            previews.append(item)
        else:
            sizes["results" if is_result else "sources"] += item.bytes
    return Kept(project_name(project), project, sizes["sources"], sizes["results"], tuple(previews))


def find(home: Path, others: Iterable[Path] = ()) -> Found:
    """Look in the temp folder of the system, in the projects of ``home`` and in ``others``. Nothing is changed."""
    scale = _Scale()
    folders = [*_in_temp(), *(folder for other in others for folder in _in_folder(other))]
    places = sorted(home.iterdir()) if home.is_dir() else []
    projects = tuple(_read_project(place, scale, folders) for place in places if is_project(place))
    unique = {Path(os.path.abspath(folder)): folder for folder in folders}.values()
    items = [(scale.weigh(folder), state(folder)) for folder in unique]
    return Found(
        tuple(Leftover(item.path, item.bytes, item.changed_at, found) for item, found in items),
        projects,
        scale.weigh(workspace.ASSETS) if workspace.ASSETS.is_dir() else None,
    )


def delete(folder: Path) -> bool:
    """Delete the folder of a stopped command, and the cache around it when it is empty then.

    The state is read again, because a long list can be old. Return False when another program was faster.
    """
    if state(folder) is not State.STOPPED:
        return False
    try:
        remove(folder)
    except OSError:
        if folder.exists():
            raise
        return False
    if folder.parent.parent.name == CACHE:
        with suppress(OSError):
            folder.parent.rmdir()
            folder.parent.parent.rmdir()
    return True
