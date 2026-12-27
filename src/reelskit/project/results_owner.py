"""Notes in a folder of ``output`` whose results it holds.

Projects in different places can have the same folder name, and ``output`` gives all of them the same results folder.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from reelskit.file_lock import lock
from reelskit.schema import read_object

OWNER_FILE = ".reels-project.json"
LOCK_ATTEMPTS = 20
RETRY_S = 0.05


class OtherProjectError(ValueError):
    """The folder holds the results of another project, and that project still exists."""


def _owner(folder: Path) -> Path | None:
    """Return the project that the folder belongs to. A missing or damaged note names nobody."""
    try:
        name = read_object(folder / OWNER_FILE).get("project")
    except OSError, ValueError:
        return None
    return Path(os.path.normpath(folder.resolve() / name)) if isinstance(name, str) else None


def existing_owner(folder: Path) -> Path | None:
    """Return the project that the folder belongs to. One that was moved, renamed or deleted has no ``data``."""
    owner = _owner(folder)
    return owner if owner and (owner / "data").is_dir() else None


def _is_same(owner: Path, project: Path) -> bool:
    """Compare the folders and not their names, which can differ in letter case, in short names and in links."""
    return owner.is_dir() and project.is_dir() and os.path.samefile(owner, project)


def refuse_other_project(folder: Path, project: Path) -> None:
    """A project without ``data`` was moved, renamed or deleted, so its folder is free."""
    owner = existing_owner(folder)
    if owner is None or _is_same(owner, project):
        return
    raise OtherProjectError(
        f"the results folder {folder} belongs to {owner}, not to {project.resolve()}: "
        "rename one of the two project folders, or choose another output in reels.toml"
    )


def _note(folder: Path, project: Path) -> bytes:
    """Name the project. Inside the folder where reels runs the path is relative, so a copy of it names its own one."""
    here, folder, project = Path.cwd().resolve(), folder.resolve(), project.resolve()
    if folder.is_relative_to(here) and project.is_relative_to(here):
        project = project.relative_to(folder, walk_up=True)
    return json.dumps({"project": project.as_posix()}).encode()


def _take_turn(file: int) -> None:
    """Wait for a command that starts at the same time. On a disk without locks the wait ends after a second."""
    for _ in range(LOCK_ATTEMPTS):
        try:
            lock(file)
        except OSError:
            time.sleep(RETRY_S)
        else:
            return


def claim(folder: Path, project: Path) -> None:
    """Give the folder to the project, or refuse when it belongs to another one."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / OWNER_FILE).open("ab") as file:
        _take_turn(file.fileno())
        refuse_other_project(folder, project)
        owner = _owner(folder)
        if owner is None or not _is_same(owner, project):
            file.truncate(0)
            file.write(_note(folder, project))
