"""Reads the recordings of a cut list and finds what stops a cut."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

from reelskit.delivery.recording import Recording, read_recording
from reelskit.film.clips import color_problems
from reelskit.project.cut_list import FILE_NAME, Cut, load, path_of, recording_of

PROGRAMS = ("ffmpeg", "ffprobe")


def _missing_files(project_dir: Path, cuts: Sequence[Cut]) -> list[str]:
    return [
        f"{FILE_NAME}: cuts item {number}: there is no recording {cut.file}. Put it in {project_dir / 'video'} or "
        "correct the path, which starts in the project"
        for number, cut in enumerate(cuts, start=1)
        if recording_of(project_dir, cut.file) is None
    ]


def _late_ends(cuts: Sequence[Cut], recordings: dict[str, Recording]) -> list[str]:
    """Compare every part with its recording. One frame may be missing, because times in a list are rounded."""
    return [
        f"{FILE_NAME}: cuts item {number}: to is {cut.to:g} s, but {cut.file} ends at {found.duration:.3f} s"
        for number, cut in enumerate(cuts, start=1)
        if (found := recordings.get(cut.file)) and cut.to > found.duration + 1 / found.rate
    ]


def read_recordings(project_dir: Path, cuts: Sequence[Cut]) -> tuple[dict[str, Recording], list[str]]:
    """Read every recording once and return all problems of the list together."""
    recordings: dict[str, Recording] = {}
    problems = _missing_files(project_dir, cuts)
    for name in dict.fromkeys(cut.file for cut in cuts):
        if file := recording_of(project_dir, name):
            try:
                recordings[name] = read_recording(file)
                problems += [f"{FILE_NAME}: {problem}" for problem in color_problems(name, recordings[name].source)]
            except ValueError as error:
                problems.append(f"{FILE_NAME}: {error}")
    return recordings, problems + _late_ends(cuts, recordings)


def notes(project_dir: Path) -> list[str]:
    """Return what would stop the next cut. A clip that is ready does not need its recordings any more."""
    if not path_of(project_dir).is_file():
        return []
    cuts = load(project_dir)
    if missing := [name for name in PROGRAMS if shutil.which(name) is None]:
        names = " and ".join(missing)
        skipped = "so the length, sound and colors of the clips were not checked"
        return [*_missing_files(project_dir, cuts), f"{FILE_NAME}: {names} not found in PATH, {skipped}"]
    return read_recordings(project_dir, cuts)[1]
