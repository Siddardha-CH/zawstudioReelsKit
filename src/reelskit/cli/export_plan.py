"""Decides what an export makes for every platform, and which platforms can share one picture."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from reelskit.cli import ratio
from reelskit.cli.platform_label import labelled
from reelskit.delivery.file_type import require_type
from reelskit.delivery.footage import scan
from reelskit.delivery.output import require_replaceable, require_unused
from reelskit.delivery.profiles import PLATFORMS, Platform, pick
from reelskit.delivery.settings import Choice, Settings, read_json, resolve, target_platform
from reelskit.film import spec as film
from reelskit.project.config import check_project
from reelskit.project.loudness_target import loudness_target
from reelskit.project.results import claim_results, project_name
from reelskit.schema import SpecError


@dataclass(frozen=True, slots=True)
class Target:
    """The film of one platform. The other files for the platform stand next to it."""

    settings: Settings
    film: Path

    @property
    def name(self) -> str:
        return self.settings.platform.name

    @property
    def folder(self) -> Path:
        return self.film.parent


@dataclass(frozen=True, slots=True)
class Picture:
    """Platforms whose films show the same frames. The first film is rendered, and the others are made from it."""

    targets: tuple[Target, ...]

    @property
    def settings(self) -> Settings:
        """Return the settings of the render, which looks at the text for every one of the platforms."""
        first, *others = (target.settings for target in self.targets)
        return replace(first, others=tuple(settings.platform for settings in others))


def _each(platforms: Sequence[Platform]) -> tuple[str, ...]:
    """Name every platform once. A shared name such as ``all`` stands for its platforms."""
    return tuple(dict.fromkeys(name for platform in platforms for name in platform.covers or (platform.name,)))


def platform_list(text: str) -> tuple[str, ...]:
    """Read the value of ``--platform``: names with commas between them."""
    try:
        return _each([pick(PLATFORMS, name.strip(), "platform") for name in text.split(",")])
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def platforms(args: argparse.Namespace) -> tuple[str, ...]:
    """Return the platforms from the command line, or the ones that the project is made for."""
    chosen: tuple[str, ...] | None = args.platform
    return chosen or _each([target_platform(read_json(args.project_dir / "data" / "reel.json"))])


def targets(args: argparse.Namespace) -> list[Target]:
    """Pick the settings for every platform. The footage is analysed only once."""
    project: Path = args.project_dir
    look = cache(scan)
    folder = claim_results(project)
    found = []
    for name in platforms(args):
        settings = resolve(project, Choice(args.fps, args.size, args.quality, args.ratio, name), look=look)
        file = ratio.named(project, project_name(project), settings.ratio)
        found.append(Target(settings, folder / name / f"{file}.mp4"))
    return found


def require_valid(project: Path, found: Sequence[Target]) -> None:
    """Refuse a project with a problem on any of the platforms, before the first long render."""
    shape = found[0].settings.ratio
    problems = labelled({target.name: check_project(project, shape, platform=target.name) for target in found})
    if problems:
        raise SpecError(problems)


def _require_folder(folder: Path) -> None:
    if folder.exists() and not folder.is_dir():
        raise ValueError(f"the export needs the folder {folder}, but a file has this name. Rename the file")


def require_writable(path: Path, found: Sequence[Target]) -> None:
    """Refuse a film that nobody can replace, and one that the text film itself uses."""
    recordings = [] if path.name == "motion.json" else film.load_spec(path, found[0].settings.ratio).recordings
    for target in found:
        _require_folder(target.folder)
        require_type(target.film, ".mp4")
        require_unused(target.film, [Path.cwd() / file for file in recordings])
        if target.film.exists():
            require_replaceable(target.film)


def _content(path: Path, settings: Settings) -> tuple[object, ...]:
    """Return what decides about the frames and the sound of a film.

    Only a text film has places that depend on the platform, and a platform can ask for its own loudness.
    """
    spec = None if path.name == "motion.json" else film.load_spec(path, settings.ratio, platform=settings.platform)
    loudness = loudness_target(path.parents[1], settings.platform)
    return settings.fps, spec, loudness.lufs, loudness.tolerance_lu


def _picture(found: Sequence[Target]) -> Picture:
    """Put the largest size first, because a film can only become smaller without losing sharpness."""
    return Picture(tuple(sorted(found, key=lambda target: target.settings.size.width, reverse=True)))


def pictures(path: Path, found: Sequence[Target]) -> list[Picture]:
    """Put the platforms together that can share one render."""
    groups: list[tuple[object, list[Target]]] = []
    for target in found:
        content = _content(path, target.settings)
        same = next((group for known, group in groups if known == content), None)
        if same is None:
            groups.append((content, [target]))
        else:
            same.append(target)
    return [_picture(group) for _, group in groups]
