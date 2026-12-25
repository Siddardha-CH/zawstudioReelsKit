"""Records the files that a film was made from, so that a later state of the project can be compared with it."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from reelskit.project.assets import IGNORED_FILES, sha256_file

OUTPUT_FOLDER = "out"
GENERATED_FOLDERS = frozenset({"__pycache__", "node_modules"})
FILES_WITH_LINKS = frozenset({".css", ".htm", ".html", ".js", ".json", ".mjs", ".py", ".svg"})
GIT_TIMEOUT_S = 10
_HIDDEN = (".", "~$")
_QUOTED = re.compile(r"""(["'`])(?=(.{1,300}?)\1)""")
_BARE = re.compile(r"""(?:\burl\(|\b(?:src|href)\s*=)\s*([^"'`)\s>]+)""", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SourceFile:
    """One file and its sum. A file that cannot be read has none."""

    path: str
    sha256: str | None


@dataclass(frozen=True, slots=True)
class Sources:
    """State of a project. Paths of ``project_files`` start in the project, paths of ``assets`` in the run folder.

    ``commit`` is set only for a project whose files are in a git repository.
    """

    project_files: tuple[SourceFile, ...]
    assets: tuple[SourceFile, ...] = ()
    commit: str | None = None
    uncommitted_changes: bool = False

    @property
    def unread(self) -> set[str]:
        return _unread((*self.project_files, *self.assets))


def _unread(files: Iterable[SourceFile]) -> set[str]:
    return {file.path for file in files if file.sha256 is None}


def _leads_back(folder: Path, project: Path) -> bool:
    """Tell whether a linked folder holds the link itself, because following it would find the same files again."""
    if not (folder.is_symlink() or folder.is_junction()):
        return False
    target = folder.resolve()
    return any(parent.resolve().is_relative_to(target) for parent in folder.parents if parent.is_relative_to(project))


def _project_files(project: Path) -> Iterator[Path]:
    """Yield every file of the project except finished films, hidden files and files that programs create again.

    A linked folder counts like any other one. A folder that cannot be opened stands for its files.
    """
    closed: list[Path] = []
    walk = project.walk(on_error=lambda error: closed.append(Path(error.filename)), follow_symlinks=True)
    for folder, folders, names in walk:
        skipped = GENERATED_FOLDERS | ({OUTPUT_FOLDER} if folder == project else set())
        folders[:] = [
            name
            for name in folders
            if name not in skipped and not name.startswith(_HIDDEN) and not _leads_back(folder / name, project)
        ]
        yield from (
            folder / name for name in names if not name.startswith(_HIDDEN) and name.lower() not in IGNORED_FILES
        )
    yield from closed


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _texts(item)


def _possible_links(file: Path) -> set[str]:
    """Return the texts of a file that can be the name of another file."""
    try:
        content = file.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return set()
    if file.suffix.lower() != ".json":
        return {text for _, text in _QUOTED.findall(content)} | set(_BARE.findall(content))
    try:
        return set(_texts(json.loads(content)))
    except ValueError:
        return set()


def _linked_files(file: Path, root: Path) -> Iterator[Path]:
    """Yield the files below ``root`` that a file names, from the root or from its own folder."""
    links = _possible_links(file)
    names = links | {unquote(re.split(r"[?#]", link)[0]) for link in links}
    for name in (name for name in names if "." in name):
        for start in (root / name.lstrip("/\\"), file.parent / name):
            path = Path(os.path.abspath(start))
            if path.is_relative_to(root) and path.is_file():
                yield path


def _assets(project: Path, files: Iterable[Path], root: Path) -> set[Path]:
    """Follow the links of the project files to the files outside of the project, such as shared fonts and music."""
    found: set[Path] = set()
    waiting = list(files)
    while waiting:
        file = waiting.pop()
        if file.suffix.lower() in FILES_WITH_LINKS:
            linked = {path for path in _linked_files(file, root) if not path.is_relative_to(project)}
            waiting += linked - found
            found |= linked
    return found


def _sum(file: Path) -> str | None:
    """Return no sum for a file that another program holds open, or for a link to a disk that is not connected."""
    try:
        return sha256_file(file)
    except OSError:
        return None


def _sums(files: Iterable[Path], start: Path) -> tuple[SourceFile, ...]:
    paths = sorted((file.relative_to(start).as_posix(), file) for file in files)
    return tuple(SourceFile(name, _sum(file)) for name, file in paths)


def _git(project: Path, *arguments: str) -> str:
    """Return the answer of git, or an empty text when git is missing or refuses."""
    program = shutil.which("git")
    if program is None:
        return ""
    command = [program, "--no-optional-locks", "-C", str(project), *arguments]
    try:
        result = subprocess.run(
            command, capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=GIT_TIMEOUT_S
        )
    except OSError, subprocess.TimeoutExpired:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _commit(project: Path) -> str | None:
    """Return the current commit. It says nothing about a project that git ignores, as it does in ``work``."""
    return _git(project, "rev-parse", "HEAD") or None if _git(project, "ls-files", "--", ".") else None


def snapshot(project: Path, root: Path) -> Sources:
    """Hash the project files and the files that they use."""
    project, root = Path(os.path.abspath(project)), Path(os.path.abspath(root))
    files = list(_project_files(project))
    commit = _commit(project)
    changed = commit is not None and bool(_git(project, "status", "--porcelain", "--", "."))
    return Sources(_sums(files, project), _sums(_assets(project, files, root), root), commit, changed)


def _comparable(files: Iterable[SourceFile], unread: set[str]) -> dict[str, str | None]:
    """Return the sums by path, without the files that cannot be read and all files below such a folder."""
    return {
        file.path: file.sha256
        for file in files
        if unread.isdisjoint((file.path, *map(str, PurePosixPath(file.path).parents)))
    }


def not_compared(before: Sources, now: Sources) -> list[str]:
    """Return the files and folders without a sum in one of two states. Nobody knows whether they changed."""
    return sorted(before.unread | now.unread)


def differences(before: Sources, now: Sources) -> list[str]:
    """Say which files changed, were added or were removed since an earlier state, as far as it is certain."""
    found: list[str] = []
    for files, current in ((before.project_files, now.project_files), (before.assets, now.assets)):
        unread = _unread((*files, *current))
        old, new = (_comparable(group, unread) for group in (files, current))
        found += [f"changed {path}" for path in old if path in new and old[path] != new[path]]
        found += [f"added {path}" for path in new if path not in old]
        found += [f"removed {path}" for path in old if path not in new]
    return found
