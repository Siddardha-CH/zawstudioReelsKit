"""Decide which files a film page may read. The page can come from somebody else, so everything else stays closed."""

from __future__ import annotations

import ntpath
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath
from urllib.parse import unquote

from reelskit.project.workspace import ASSETS, PROJECTS

RUNTIME = Path(__file__).parent / "runtime"
RUNTIME_NAME = "@reelskit"
PROJECT_FILE = Path("data") / "motion.json"
CACHE = ".cache"

FIX = "copy it there or name its folder in allow_folders of motion.json"
OUTSIDE = f"it is outside the project and work/assets/, so {FIX}"
LINKED = "a link on this path leads outside, so copy the files instead"
HIDDEN = "names that start with a dot stay private"
UNCLEAR = "the path must not hold .., a backslash, a drive or a name that Windows reserves"
UNREADABLE = "the path cannot be read"
MISSING = "there is no such folder where reels runs"
TOO_WIDE = "it holds all projects, so name only the folder that the page needs"


class Refused(ValueError):
    """Raised for a path that stays closed. The server sends the reason in its status line, so it is plain ASCII."""


def _is_unclear(name: str) -> bool:
    """Find a name that Windows reads in its own way, because it could pass a check and then open another file."""
    if name == ".." or "\0" in name:
        return True
    return os.name == "nt" and ("\\" in name or ":" in name or ntpath.isreserved(name))


def _names(path: str) -> list[str]:
    names = [name for name in path.split("/") if name not in ("", ".")]
    if any(map(_is_unclear, names)):
        raise Refused(UNCLEAR)
    return names


def _resolve(path: Path) -> Path:
    """Follow every link. The end of the path may be missing, but a link that cannot be read is refused."""
    try:
        return Path(os.path.realpath(path, strict=os.path.ALLOW_MISSING))
    except OSError:
        raise Refused(UNREADABLE) from None


def _refuse_hidden(path: PurePath) -> None:
    """Keep ``.env``, ``.git`` and similar names private. The cache holds only files that the kit made for the page."""
    if any(name.startswith(".") and name != CACHE for name in path.parts):
        raise Refused(HIDDEN)


def _holds_projects(root: Path, folder: Path) -> bool:
    projects = _resolve(root / PROJECTS)
    return projects.is_dir() and projects.is_relative_to(folder)


def project_folder(root: Path, page: str) -> Path | None:
    """Return the project of a page as a path from the root: the nearest folder above it with ``data/motion.json``."""
    project = next((folder for folder in Path(page).parents if (root / folder / PROJECT_FILE).is_file()), None)
    return None if project is None or _holds_projects(root, _resolve(root / project)) else project


def _named_folder(root: Path, name: str) -> Path:
    """Return an entry of ``allow_folders``. The list can come with a foreign page, so it cannot open all projects."""
    folder = _resolve(root.joinpath(*_names(name)))
    if folder == root or _holds_projects(root, folder):
        raise Refused(TOO_WIDE)
    if not folder.is_relative_to(root):
        raise Refused(LINKED)
    _refuse_hidden(folder.relative_to(root))
    if not folder.is_dir():
        raise Refused(MISSING)
    return folder


@dataclass(frozen=True, slots=True)
class Access:
    """The folders that one film page may read, as real paths."""

    root: Path
    folders: tuple[Path, ...]

    def find(self, address: str) -> Path:
        """Return the real path of the file that a request asks for."""
        try:
            path = unquote(address.partition("?")[0].partition("#")[0], errors="strict")
        except UnicodeDecodeError:
            raise Refused(UNCLEAR) from None
        return self.locate(path)

    def locate(self, path: str) -> Path:
        """Return the real path of a file. A closed path is refused in the same way when nothing exists there."""
        names = _names(path)
        asked = RUNTIME.joinpath(*names[1:]) if names[:1] == [RUNTIME_NAME] else self.root.joinpath(*names)
        file = _resolve(asked)
        folder = next(filter(file.is_relative_to, self.folders), None)
        if folder is None:
            raise Refused(LINKED if any(map(asked.is_relative_to, self.folders)) else OUTSIDE)
        _refuse_hidden(file.relative_to(folder))
        if not file.is_file():
            raise FileNotFoundError(path)
        return file


def film_access(root: Path, page: str, allow_folders: Sequence[str] = ()) -> Access:
    """Open the project of the page, the shared files, the animation library and the named folders."""
    root = root.resolve()
    named = [_named_folder(root, name) for name in allow_folders]
    project = project_folder(root, page)
    own = [] if project is None else [_resolve(root / project)]
    return Access(root, (*own, _resolve(root / ASSETS), RUNTIME.resolve(), *named))


def problems(root: Path, page: str, allow_folders: Sequence[str]) -> list[str]:
    """List what the server would refuse. A missing page is reported elsewhere."""
    found: list[str] = []
    for name in allow_folders:
        try:
            _named_folder(root.resolve(), name)
        except Refused as reason:
            found.append(f"motion.json: allow_folders cannot open {name}: {reason}")
    if found:
        return found
    try:
        film_access(root, page, allow_folders).locate(Path(page).as_posix())
    except Refused as reason:
        found.append(f"motion.json: the film cannot open the page {page}: {reason}")
    except FileNotFoundError:
        pass
    return found
