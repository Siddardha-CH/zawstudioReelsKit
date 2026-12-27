"""Checks of the sounds in ``tracks``: their files, scenes, times and lengths."""

from __future__ import annotations

import shutil
from collections import defaultdict
from difflib import get_close_matches
from pathlib import Path

from reelskit.film.soundtrack import remaining
from reelskit.film.spec import MUSIC, FilmSpec, SoundTrack
from reelskit.film.tracks import start_of

AUDIBLE_CUT_S = 0.05


def _name_problems(spec: FilmSpec) -> list[str]:
    scenes: defaultdict[str, list[int]] = defaultdict(list)
    for number, scene in enumerate(spec.scenes, start=1):
        scenes[scene.name].append(number)
    return [
        f"scenes {' and '.join(map(str, numbers))} have the same name '{name}', give each scene its own"
        for name, numbers in scenes.items()
        if name and len(numbers) > 1
    ]


def _unknown_scene(name: str, spec: FilmSpec) -> str:
    names = [scene.name for scene in spec.scenes if scene.name]
    if not names:
        return f'no scene has the name \'{name}\', add "name": "{name}" to the scene that the sound follows'
    close = get_close_matches(name, names, n=1)
    advice = f"did you mean '{close[0]}'?" if close else f"the names are: {', '.join(names)}"
    return f"no scene has the name '{name}', {advice}"


def _time_problems(track: SoundTrack, spec: FilmSpec) -> list[str]:
    if track.scene is not None and track.scene not in {scene.name for scene in spec.scenes if scene.name}:
        return [_unknown_scene(track.scene, spec)]
    start = round(start_of(track, spec), 3)
    if start < 0:
        return [f"starts {-start:g} s before the film, raise at to {track.at - start:g} or more"]
    if start >= spec.duration_s:
        return [f"starts at {start:g} s, but the film ends at {spec.duration_s:g} s, choose a lower at"]
    if track.fade_in_s + track.fade_out_s > spec.duration_s - start:
        return ["the fades are longer than the rest of the film"]
    return []


def _length_problems(track: SoundTrack, root: Path) -> list[str]:
    try:
        left = remaining(track, root)
    except ValueError as error:
        return [str(error)]
    if left > 0:
        return []
    return [f"start_s is {track.start_s:g}, but {track.file} lasts {left + track.start_s:.1f} s"]


def track_problems(spec: FilmSpec, root: Path) -> list[str]:
    """Return what stops a sound from playing at its time. Without ffprobe the lengths of the files are not checked."""
    problems = _name_problems(spec)
    can_read = shutil.which("ffprobe") is not None
    for number, track in enumerate(spec.tracks, start=1):
        found = _time_problems(track, spec)
        if not (root / track.file).is_file():
            found.append(f"missing {track.role} file: {track.file} (put it in work/assets/music)")
        elif can_read:
            found += _length_problems(track, root)
        problems += [f"track {number}: {problem}" for problem in found]
    return problems


def track_notes(spec: FilmSpec, root: Path) -> list[str]:
    """Name each voice and effect that the end of the film cuts off. Music usually lasts longer than its film."""
    if spec.tracks and shutil.which("ffprobe") is None:
        return ["ffprobe not found in PATH, so the length of the files in tracks was not checked"]
    notes: list[str] = []
    for number, track in enumerate(spec.tracks, start=1):
        if track.role == MUSIC or track.fade_out_s:
            continue
        cut = remaining(track, root) - (spec.duration_s - start_of(track, spec))
        if cut > AUDIBLE_CUT_S:
            advice = "start it earlier, or add fade_out_s"
            notes.append(f"track {number}: the film ends {cut:.2f} s before the end of {track.file}, {advice}")
    return notes
