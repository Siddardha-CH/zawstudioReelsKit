"""Decides which loudness a film should have. Every command that needs the number asks here."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from reelskit.delivery.freshness import RESULTS
from reelskit.delivery.profiles import Platform
from reelskit.delivery.settings import engine_file, read_json, target_platform
from reelskit.film import spec as film
from reelskit.film.spec import FilmSpec
from reelskit.motion import spec as motion
from reelskit.motion.spec import MotionSpec
from reelskit.project import workspace
from reelskit.project.results import results_folder
from reelskit.project.results_owner import OtherProjectError, existing_owner
from reelskit.schema import SpecError
from reelskit.sound.target import DEFAULT, LoudnessTarget, target_problems
from reelskit.standards import TARGET_LUFS


def _load(path: Path) -> MotionSpec | FilmSpec:
    return motion.load_spec(path) if path.name == "motion.json" else film.load_spec(path)


def _settings(project: Path) -> dict[str, Any]:
    """Read ``reel.json`` and check only what decides about the loudness, because the film can be finished already."""
    config = read_json(project / "data" / "reel.json")
    found = target_problems("target_lufs", config.get("target_lufs"))
    try:
        target_platform(config)
    except ValueError as error:
        found.append(str(error))
    if found:
        raise SpecError([f"reel.json: {problem}" for problem in found])
    return config


def loudness_target(project: Path, chosen: Platform | None = None) -> LoudnessTarget:
    """Take the target from the film file, ``reel.json``, the platform or the default, in this order.

    ``chosen`` is a platform that takes the place of the one of the project.
    """
    path, config = engine_file(project), _settings(project)
    film_file = (_load(path).chosen_lufs, f"from {path.name}") if path else (None, "")
    return _first_of(config, chosen or target_platform(config), film_file)


def _first_of(config: dict[str, Any], platform: Platform, film_file: tuple[float | None, str]) -> LoudnessTarget:
    options = (
        film_file,
        (config.get("target_lufs"), "from reel.json"),
        (platform.target_lufs, f"from the platform {platform.name}"),
        (TARGET_LUFS, DEFAULT),
    )
    lufs, source = next((lufs, source) for lufs, source in options if lufs is not None)
    return LoudnessTarget(float(lufs), source, platform.tolerance_lu)


def with_target[Spec: MotionSpec | FilmSpec](spec: Spec, target: LoudnessTarget) -> Spec:
    """Give a film the target of its project. Without a chosen number the film stays as it is written."""
    return spec if target.source == DEFAULT else replace(spec, target_lufs=target.lufs, audio_lufs=None)


def after_volume(target: LoudnessTarget, spec: FilmSpec) -> LoudnessTarget:
    """Lower the target by the volumes in ``film.json``, which make the finished film quieter on purpose."""
    if not spec.volume_db:
        return target
    return replace(target, lufs=target.lufs + spec.volume_db, source=f"{target.source}, lowered by its volume")


def finished_target(project: Path) -> LoudnessTarget:
    """Return the loudness that the finished film of a project should have."""
    target, path = loudness_target(project), engine_file(project)
    return after_volume(target, film.load_spec(path)) if path and path.name == "film.json" else target


def _film_problems(path: Path) -> list[str]:
    """Return why the film file cannot give a target."""
    try:
        return [f"{path.name}: {problem}" for problem in _load(path).loudness_problems()]
    except SpecError as error:
        return error.problems


def measured_target(project: Path) -> tuple[LoudnessTarget, list[str]]:
    """Return the target to measure a finished film against, and the problems of a file that cannot give one.

    Somebody can be working on the project, so the next source counts instead of a film file with a mistake.
    """
    try:
        read_json(project / "data" / "reel.json")
    except SpecError as error:
        return LoudnessTarget(), error.problems
    path = engine_file(project)
    if path and (found := _film_problems(path)):
        config = _settings(project)
        return _first_of(config, target_platform(config), (None, "")), found
    return finished_target(project), []


def planned_target(project: Path) -> LoudnessTarget | None:
    """Return the target of the finished film, or None for a project without a film or an animation without sound."""
    path = engine_file(project)
    if path is None or (path.name == "motion.json" and motion.load_spec(path).score is None):
        return None
    return finished_target(project)


def _results(project: Path) -> Path | None:
    """Return the full path of the results, or None when their folder belongs to another project."""
    try:
        return Path(os.path.abspath(results_folder(project)))
    except OtherProjectError:
        return None


def project_of(film: Path) -> Path | None:
    """Return the project that keeps a finished film or one of its saved versions in its results.

    ``out`` lies in its project, and a folder from ``reels.toml`` has a note with its project. Without the note it is
    compared with the folder of every project.
    """
    folders = Path(os.path.abspath(film)).parents
    named = (out.parent for out in folders if out.name == RESULTS and (out.parent / "data" / "reel.json").is_file())
    owners = (owner for folder in folders if (owner := existing_owner(folder)))
    projects = (file.parents[1] for file in workspace.PROJECTS.glob("*/data/reel.json"))
    others = (project for project in projects if _results(project) in folders)
    return next(named, None) or next(owners, None) or next(others, None)
