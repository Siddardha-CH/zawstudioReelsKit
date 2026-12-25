"""Collects what happens in a film and when: its sound, scene changes, texts and beats."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path

from reelskit.delivery.runner import require_ffmpeg, run_ffmpeg
from reelskit.film import clips
from reelskit.film.ffmpeg import soundtrack
from reelskit.film.soundtrack import has_sound, tone
from reelskit.film.spec import FilmSpec
from reelskit.motion.render import compose_score, packages_fix
from reelskit.motion.spec import MotionSpec
from reelskit.project import captions
from reelskit.project.beats import FILE_NAME as BEATS_FILE
from reelskit.project.captions import Caption
from reelskit.schema import build, read_object
from reelskit.sound.levels import Hit, Levels, find_hits, measure

SCENE_CHANGE_SCORE = 10
SCORE_FILES = (".py", ".pyc")
_CHANGE = re.compile(r"^lavfi\.scd\.time=(\S+)$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Beats:
    """Beats of the music in seconds of the film. ``bars`` holds the first beat of every bar."""

    beats: tuple[float, ...] = ()
    bars: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class Timeline:
    """Everything the picture shows. ``changes`` is None when nobody knows where the scenes change."""

    name: str
    duration: float
    levels: Levels
    hits: tuple[Hit, ...]
    sound_source: str
    changes: tuple[float, ...] | None
    change_source: str
    texts: dict[str, list[Caption]]
    beats: Beats


def finished_film(project: Path) -> Path:
    return project / "out" / f"{Path(os.path.abspath(project)).name}.mp4"


def load_beats(path: Path) -> Beats:
    """Read the times of ``beats.json``. Its other fields describe the music and are not needed here."""
    known = {field.name for field in fields(Beats)}
    return build(Beats, {name: value for name, value in read_object(path).items() if name in known}, path.name)


def _page_files(page: Path, results: Path) -> list[Path]:
    """Return the files next to a film page without the sound code and without the results of earlier commands."""
    files = (file for file in page.resolve().parent.rglob("*") if file.suffix not in SCORE_FILES)
    return [file for file in files if results.resolve() not in file.parents and file.is_file()]


def _sound_files(spec: MotionSpec | FilmSpec, root: Path, results: Path) -> list[Path]:
    if isinstance(spec, MotionSpec):
        return sorted((root / spec.score).parent.rglob("*.py")) if spec.score else []
    if spec.composition:
        return _page_files(root / spec.composition, results)
    return [root / name for name in spec.recordings]


def _outdated(film: Path, files: Iterable[Path]) -> str:
    """Say why a finished film does not show the project as it is now. The text is empty when it does."""
    if not film.is_file():
        return f"{film.name} is missing"
    newest = max(file.stat().st_mtime for file in files)
    return f"{film.name} is older than the project" if newest > film.stat().st_mtime else ""


def _project_sound(spec: MotionSpec | FilmSpec, root: Path, target: Path) -> Path:
    """Make the sound of the film without its picture, as a render does."""
    if isinstance(spec, MotionSpec):
        try:
            return compose_score(spec, root, target) or target
        except ModuleNotFoundError as error:
            raise RuntimeError(f"missing package: {error.name}. Run: {packages_fix()}") from None
    with soundtrack(spec, root, clips.read_parts(spec, root)) as track:
        if track is None:
            source, graph = [], ";".join(tone(spec.duration_s, spec.audio_lufs))
        else:
            source, graph = ["-i", str(track.file)], f"[0:a:0]{track.filters}[aout]"
        run_ffmpeg(*source, "-filter_complex", graph, "-map", "[aout]", "-t", f"{spec.duration_s:g}", target)
    return target


def _require_sound(spec: MotionSpec | FilmSpec, project: Path, reason: str) -> None:
    film = finished_film(project)
    if isinstance(spec, MotionSpec) and spec.score is None:
        raise ValueError("the film has no sound to show: motion.json has no score, a Python file with compose()")
    if isinstance(spec, FilmSpec) and spec.composition and reason:
        raise ValueError(f"{reason}, and only a render makes the sound of a composition: run `reels render` first")
    if not reason and not has_sound(film):
        raise ValueError(f"the film has no sound to show: {film} has no sound track")


def _measure_sound(spec: MotionSpec | FilmSpec, duration: float, film: Path, reason: str) -> tuple[Levels, str]:
    if not reason:
        return measure(film, duration), f"read from the finished film {film.name}"
    with tempfile.TemporaryDirectory(prefix="reels-wave-") as folder:
        sound = _project_sound(spec, Path.cwd(), Path(folder) / "sound.wav")
        return measure(sound, duration), f"made from the project, because {reason}"


def found_changes(film: Path) -> list[float]:
    """Find the cuts of a finished film. A slow fade changes too little between two frames to count."""
    filters = f"scale=180:-2,scdet=threshold={SCENE_CHANGE_SCORE},metadata=print:key=lavfi.scd.time:file=-"
    output = run_ffmpeg("-i", film, "-map", "0:v:0", "-vf", filters, "-f", "null", "-")
    return [float(time) for time in _CHANGE.findall(output.decode("utf-8", "replace"))]


def _find_changes(spec: MotionSpec | FilmSpec, film: Path, reason: str) -> tuple[list[float] | None, str]:
    if isinstance(spec, FilmSpec) and not spec.composition:
        return sorted({time for scene in spec.scenes for time in (scene.start, scene.end)}), "written in film.json"
    if reason:
        return None, f"unknown, because {reason}"
    return found_changes(film), f"found in the finished film {film.name}"


def _texts(spec: MotionSpec | FilmSpec, root: Path, data: Path) -> dict[str, list[Caption]]:
    blocks = spec.blocks.values() if isinstance(spec, FilmSpec) else ()
    own = spec.captions if isinstance(spec, FilmSpec) else None
    file = root / own.file if own else data / captions.FILE_NAME
    texts = {
        "scenes": [Caption(block.start, block.end, block.text) for block in blocks],
        "captions": captions.load(file) if file.is_file() else [],
    }
    return {name: found for name, found in texts.items() if found}


def read_timeline(project: Path, engine: Path, spec: MotionSpec | FilmSpec) -> Timeline:
    """Read a film from its finished file where that is up to date, and from the project where it is not."""
    require_ffmpeg()
    root, film = Path.cwd(), finished_film(project)
    sound_reason = _outdated(film, [engine, *_sound_files(spec, root, film.parent)])
    page = spec.page if isinstance(spec, MotionSpec) else spec.composition
    picture_reason = _outdated(film, [engine, *(_page_files(root / page, film.parent) if page else ())])
    _require_sound(spec, project, sound_reason)
    duration = spec.duration if isinstance(spec, MotionSpec) else spec.duration_s
    levels, sound_source = _measure_sound(spec, duration, film, sound_reason)
    changes, change_source = _find_changes(spec, film, picture_reason)
    beats = engine.with_name(BEATS_FILE)
    return Timeline(
        name=film.stem,
        duration=duration,
        levels=levels,
        hits=tuple(find_hits(levels.averages)),
        sound_source=sound_source,
        changes=None if changes is None else tuple(time for time in changes if 0 < time < duration),
        change_source=change_source,
        texts=_texts(spec, root, engine.parent),
        beats=load_beats(beats) if beats.is_file() else Beats(),
    )
