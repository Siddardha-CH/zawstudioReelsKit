"""Records the files that a film was made from, so that a later state of the project can be compared with it."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from reelskit.delivery.freshness import project_files
from reelskit.project.assets import sha256_file
from reelskit.project.used_assets import linked_files

GIT_TIMEOUT_S = 10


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


def _assets(project: Path, files: Iterable[Path], root: Path) -> set[Path]:
    """Return the files outside of the project that it uses, such as shared fonts and music."""
    linked = linked_files(files, root)
    return {file for file in linked if file.is_relative_to(root) and not file.is_relative_to(project)}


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
    files = list(project_files(project))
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
