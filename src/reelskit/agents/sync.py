from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import NamedTuple

from reelskit.agents.skills import discover
from reelskit.project.assets import safe_relative_path
from reelskit.schema import SpecError

RECORD_NAME = ".reels-sync.json"
TARGETS: dict[str, Path | None] = {
    "codex": None,
    "claude-code": Path(".claude") / "skills",
}


class SyncResult(NamedTuple):
    copied: list[Path]
    removed: list[Path]


def _files(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def _read_record(target: Path) -> set[str]:
    """Return the files written by the previous sync, relative to the agent folder."""
    path = target / RECORD_NAME
    if not path.is_file():
        return set()
    try:
        return {str(safe_relative_path(name)) for name in json.loads(path.read_text(encoding="utf-8"))["files"]}
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{path} is damaged, delete it and sync again: {error}") from None


def _same_content(first: Path, second: Path) -> bool:
    return second.is_file() and first.read_bytes() == second.read_bytes()


def _remove(target: Path, name: str) -> None:
    """Delete one file and the folders that it leaves empty."""
    path = target / name
    path.unlink(missing_ok=True)
    for folder in path.parents:
        if folder == target or (folder.is_dir() and any(folder.iterdir())):
            return
        if folder.is_dir():
            folder.rmdir()


def sync(agent: str, root: Path) -> SyncResult:
    """Make the agent folder match ``.agents/skills`` and leave files that a sync did not create alone."""
    if agent not in TARGETS:
        raise ValueError(f"unknown agent '{agent}'. Available: {', '.join(sorted(TARGETS))}")
    folder = TARGETS[agent]
    if folder is None:
        return SyncResult([], [])
    skills, problems = discover(root)
    if problems:
        raise SpecError([f"skills have problems: {problems[0]}", *problems[1:]])
    target = root / folder
    previous = _read_record(target)
    sources = {
        f"{skill.name}/{name}": skill.path.parent / name for skill in skills for name in _files(skill.path.parent)
    }
    owned = {name.split("/", 1)[0] for name in previous}
    for skill in skills:
        own = target / skill.name
        if skill.name not in owned and own.exists() and not _same_content(skill.path, own / skill.path.name):
            raise ValueError(f"{own} was not created by a sync, rename or remove it first")

    for name, source in sources.items():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target / name)
    for name in sorted(previous - set(sources)):
        _remove(target, name)
    target.mkdir(parents=True, exist_ok=True)
    (target / RECORD_NAME).write_text(json.dumps({"files": sorted(sources)}, indent=2) + "\n", encoding="utf-8")
    names = {skill.name for skill in skills}
    return SyncResult([target / skill.name for skill in skills], [target / name for name in sorted(owned - names)])
