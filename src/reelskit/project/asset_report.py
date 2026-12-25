"""Finds equal, similar and unused assets. It only reads files, a person decides what to delete."""

from __future__ import annotations

import shutil
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import chain
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from reelskit.delivery.freshness import CREATED_BY_PROGRAMS, RESULTS
from reelskit.project import picture_match, workspace
from reelskit.project.asset_usage import ASSETS_WITH_PATHS, SEARCHED_TYPES, Source, Usage, find_usage, is_searched
from reelskit.project.assets import sha256_file

EXAMPLES = Path("examples")
PROJECT_ASSETS = "assets"
TEXT_TYPES = (SEARCHED_TYPES - ASSETS_WITH_PATHS) | {".md", ".pdf", ".srt", ".vtt"}
NAMED_FILES = 5


class Asset(NamedTuple):
    """A file as a path from the root, with its size in bytes."""

    path: str
    size: int


@dataclass(frozen=True, slots=True)
class AssetReport:
    """The facts about the assets, the largest files first. ``problems`` says what was not read or not compared."""

    assets: list[Asset]
    usage: dict[str, Usage]
    equal: list[list[Asset]]
    similar: list[list[Asset]]
    projects: int
    problems: list[str]

    @property
    def unused(self) -> list[Asset]:
        return [asset for asset in self.assets if not any(self.usage[asset.path])]

    @property
    def maybe_used(self) -> list[Asset]:
        return [asset for asset in self.assets if self.usage[asset.path].maybe and not self.usage[asset.path].certain]


class _Found(NamedTuple):
    assets: list[Path]
    sources: list[Source]
    projects: set[str]


def total_size(assets: Iterable[Asset]) -> int:
    return sum(asset.size for asset in assets)


def _by_size(asset: Asset) -> tuple[int, str]:
    return -asset.size, asset.path


def _spare_size(group: Sequence[Asset]) -> int:
    """Return the size of a group without its largest file, because one file stays."""
    return total_size(group) - max(asset.size for asset in group)


def _type(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _from_root(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_skipped(name: str) -> bool:
    return name.startswith(".") or name.lower() in CREATED_BY_PROGRAMS


def _files(folder: Path, root: Path, problems: list[str]) -> Iterator[Path]:
    def unreadable(error: OSError) -> None:
        problems.append(f"cannot read {_from_root(Path(error.filename), root)}: {error.strerror}")

    for place, folders, names in folder.walk(on_error=unreadable):
        folders[:] = [name for name in folders if not _is_skipped(name)]
        for file in (place / name for name in names if not _is_skipped(name)):
            if file.is_symlink() or file.is_junction():
                problems.append(
                    f"{_from_root(file, root)} is a link and was not followed, "
                    "so assets that are used only behind it look unused"
                )
            else:
                yield file


def _project_folder(root: Path, folder: Path) -> Path:
    """Return the path from the root of a folder with projects that is not one of the usual two."""
    place = (root / folder).resolve()
    if not place.is_dir():
        raise ValueError(f"cannot find the folder {folder}, give the folder that holds the projects")
    if not place.is_relative_to(root.resolve()):
        raise ValueError(
            f"the folder {folder} is outside of {root}, run the command in a folder that holds work/ and {folder.name}/"
        )
    return place.relative_to(root.resolve())


def _outermost(folders: Iterable[Path]) -> list[Path]:
    """Drop every folder that lies in another one, so that no file is read twice."""
    known = dict.fromkeys(folders)
    return [folder for folder in known if not any(folder != other and folder.is_relative_to(other) for other in known)]


def _project(path: PurePosixPath, project_folders: Iterable[Path]) -> tuple[str, PurePosixPath]:
    """Return the project of a file and its path in there. Only a project in the usual folder goes by its short name."""
    if not path.is_relative_to(workspace.ASSETS.as_posix()):
        for folder in project_folders:
            place = PurePosixPath(folder.as_posix())
            if path.is_relative_to(place) and len(inner := path.relative_to(place).parts) > 1:
                return inner[0] if folder == workspace.PROJECTS else str(place / inner[0]), PurePosixPath(*inner[1:])
    return "", path


def _is_asset(path: PurePosixPath, inner: PurePosixPath) -> bool:
    """Leave out texts, licenses and examples, because a person does not clean them up."""
    if _type(path.name) in TEXT_TYPES or path.is_relative_to(EXAMPLES.as_posix()):
        return False
    return path.is_relative_to(workspace.ASSETS.as_posix()) or inner.is_relative_to(PROJECT_ASSETS)


def _collect(root: Path, project_folders: Sequence[Path], problems: list[str]) -> _Found:
    found = _Found([], [], set())
    folders = [root / folder for folder in _outermost([workspace.WORK, *project_folders])]
    for file in chain.from_iterable(_files(folder, root, problems) for folder in folders if folder.is_dir()):
        path = PurePosixPath(_from_root(file, root))
        project, inner = _project(path, project_folders)
        if project:
            found.projects.add(project)
        if _is_asset(path, inner):
            found.assets.append(file)
        if is_searched(path):
            found.sources.append(Source(str(path), project or str(path), inner.is_relative_to(RESULTS)))
    return found


def _equal(assets: Iterable[Asset], root: Path, problems: list[str]) -> list[list[Asset]]:
    """Group files with the same content. A file with a size of its own is not read at all."""
    sizes: defaultdict[int, list[Asset]] = defaultdict(list)
    for asset in assets:
        sizes[asset.size].append(asset)
    groups: defaultdict[str, list[Asset]] = defaultdict(list)
    for asset in chain.from_iterable(group for size, group in sizes.items() if size and len(group) > 1):
        try:
            groups[sha256_file(root / asset.path)].append(asset)
        except OSError as error:
            problems.append(f"cannot read {asset.path}: {error.strerror}")
    return sorted((group for group in groups.values() if len(group) > 1), key=_spare_size, reverse=True)


def _similar(assets: Iterable[Asset], root: Path, problems: list[str]) -> list[list[Asset]]:
    pictures = {root / asset.path: asset for asset in assets if _type(asset.path) in picture_match.PICTURE_TYPES}
    if len(pictures) < 2:
        return []
    if shutil.which("ffmpeg") is None:
        problems.append("similar pictures were not searched, because ffmpeg is missing: run `reels doctor`")
        return []
    prints = picture_match.fingerprints(list(pictures))
    unreadable = [pictures[file].path for file, found in prints.items() if found is None]
    if unreadable:
        names = ", ".join(unreadable[:NAMED_FILES]) + (", ..." if len(unreadable) > NAMED_FILES else "")
        problems.append(f"ffmpeg cannot read {len(unreadable)} of the pictures, so they were not compared: {names}")
    groups = picture_match.similar({file: found for file, found in prints.items() if found})
    found = [sorted((pictures[file] for file in group), key=_by_size) for group in groups]
    return sorted(found, key=_spare_size, reverse=True)


def _measured(files: Iterable[Path], root: Path, problems: list[str]) -> Iterator[Asset]:
    for file in files:
        try:
            yield Asset(_from_root(file, root), file.stat().st_size)
        except OSError as error:
            problems.append(f"cannot read {_from_root(file, root)}: {error.strerror}")


def search(root: Path, more_projects: Path | None = None) -> AssetReport:
    """Report on the assets of ``work``, used by the projects there, in ``examples`` and in one more folder."""
    more = [] if more_projects is None else [_project_folder(root, more_projects)]
    problems: list[str] = []
    found = _collect(root, [workspace.PROJECTS, EXAMPLES, *more], problems)
    assets = sorted(_measured(found.assets, root, problems), key=_by_size)
    equal = _equal(assets, root, problems)
    copies = {asset for group in equal for asset in group[1:]}
    return AssetReport(
        assets=assets,
        usage=find_usage(root, found.sources, [asset.path for asset in assets], problems),
        equal=equal,
        similar=_similar([asset for asset in assets if asset not in copies], root, problems),
        projects=len(found.projects),
        problems=problems,
    )
