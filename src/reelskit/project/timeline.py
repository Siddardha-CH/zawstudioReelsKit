"""Collects what happens in a film and when: its sound, scene changes, texts and beats."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

from reelskit.delivery.freshness import changed_file, inputs
from reelskit.delivery.runner import require_ffmpeg, run_ffmpeg
from reelskit.delivery.video_input import sound_input, video_input
from reelskit.film import clips
from reelskit.film.ffmpeg import soundtrack
from reelskit.film.soundtrack import has_sound, tone
from reelskit.film.spec import FilmSpec
from reelskit.motion.camera import MotionError
from reelskit.motion.render import compose_score, packages_fix, read_cues
from reelskit.motion.spec import MotionSpec
from reelskit.project import captions
from reelskit.project.assets import FILE_TYPES
from reelskit.project.beats import FILE_NAME as BEATS_FILE
from reelskit.project.captions import Caption
from reelskit.project.used_assets import WEB_TYPES
from reelskit.schema import build, read_object
from reelskit.sound.cues import Cue, warn
from reelskit.sound.levels import Hit, Levels, find_hits, measure

SCENE_CHANGE_SCORE = 10
SOUND_TYPES = FILE_TYPES[("music",)] | {".py"}
CUE_LENGTH_S = 0.1
PICTURE_TYPES = WEB_TYPES.union(
    *(FILE_TYPES[folders] for folders in (("photos", "brand"), ("fonts",), ("animations",)))
)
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


def _outdated(film: Path, files: Iterable[Path]) -> str:
    """Say why a finished film does not show the project as it is now. The text is empty when it does."""
    if not film.is_file():
        return f"{film.name} is missing"
    return f"{film.name} is older than the project" if changed_file(files, film) else ""


def _page_cues(spec: MotionSpec | FilmSpec, root: Path) -> tuple[Cue, ...]:
    """Read the cues of a film page. A film with a score has a sound to show even when its page does not open."""
    if isinstance(spec, FilmSpec):
        return ()
    try:
        return read_cues(spec, root)
    except MotionError as error:
        if spec.score is None:
            raise
        warn(f"the cues of the film page were not read, so the picture is without them: {error}")
        return ()


def _silent_types(spec: MotionSpec | FilmSpec, cues: Sequence[Cue]) -> frozenset[str]:
    """Return the types of files that change only the picture. A page can also hold a whole sound track or cues."""
    if isinstance(spec, FilmSpec) and spec.composition is not None:
        return frozenset()
    return PICTURE_TYPES - WEB_TYPES if cues else PICTURE_TYPES


def _project_sound(spec: MotionSpec | FilmSpec, root: Path, target: Path, cues: Sequence[Cue]) -> Path:
    """Make the sound of the film without its picture, as a render does."""
    if isinstance(spec, MotionSpec):
        try:
            sound = compose_score(spec, root, target, cues)
        except ModuleNotFoundError as error:
            raise RuntimeError(f"missing package: {error.name}. Run: {packages_fix()}") from None
        if sound is None:
            raise ValueError("the film has no sound to show: none of the cues in its page can be heard")
        return sound
    with soundtrack(spec, root, clips.read_parts(spec, root)) as track:
        if track is None:
            source, graph = [], ";".join(tone(spec.duration_s, spec.lufs))
        else:
            source, graph = sound_input(track.file), f"[0:a:0]{track.filters}[aout]"
        run_ffmpeg(*source, "-filter_complex", graph, "-map", "[aout]", "-t", f"{spec.duration_s:g}", target)
    return target


def _require_sound(spec: MotionSpec | FilmSpec, project: Path, reason: str, cues: Sequence[Cue]) -> None:
    film = finished_film(project)
    if isinstance(spec, MotionSpec) and spec.score is None and not cues:
        ways = "motion.json has no score, a Python file with compose(), and the page has no cue()"
        raise ValueError(f"the film has no sound to show: {ways}")
    if isinstance(spec, FilmSpec) and spec.composition and reason:
        raise ValueError(f"{reason}, and only a render makes the sound of a composition: run `reels render` first")
    if not reason and not has_sound(film):
        raise ValueError(f"the film has no sound to show: {film} has no sound track")


def _measure_sound(
    spec: MotionSpec | FilmSpec, duration: float, film: Path, reason: str, cues: Sequence[Cue]
) -> tuple[Levels, str]:
    if not reason:
        return measure(film, duration), f"read from the finished film {film.name}"
    with tempfile.TemporaryDirectory(prefix="reels-wave-") as folder:
        sound = _project_sound(spec, Path.cwd(), Path(folder) / "sound.wav", cues)
        return measure(sound, duration), f"made from the project, because {reason}"


def found_changes(film: Path) -> list[float]:
    """Find the cuts of a finished film. A slow fade changes too little between two frames to count."""
    filters = f"scale=180:-2,scdet=threshold={SCENE_CHANGE_SCORE},metadata=print:key=lavfi.scd.time:file=-"
    output = run_ffmpeg(*video_input(film), "-map", "0:v:0", "-vf", filters, "-f", "null", "-")
    return [float(time) for time in _CHANGE.findall(output.decode("utf-8", "replace"))]


def _find_changes(spec: MotionSpec | FilmSpec, film: Path, reason: str) -> tuple[list[float] | None, str]:
    if isinstance(spec, FilmSpec) and not spec.composition:
        return sorted({time for scene in spec.scenes for time in (scene.start, scene.end)}), "written in film.json"
    if reason:
        return None, f"unknown, because {reason}"
    return found_changes(film), f"found in the finished film {film.name}"


def _texts(spec: MotionSpec | FilmSpec, root: Path, data: Path, cues: Sequence[Cue]) -> dict[str, list[Caption]]:
    blocks = spec.blocks.values() if isinstance(spec, FilmSpec) else ()
    own = spec.captions if isinstance(spec, FilmSpec) else None
    file = root / own.file if own else data / captions.FILE_NAME
    texts = {
        "scenes": [Caption(block.start, block.end, block.text) for block in blocks],
        "captions": captions.load(file) if file.is_file() else [],
        "cues": [Caption(cue.at, cue.at + CUE_LENGTH_S, cue.sound) for cue in cues],
    }
    return {name: found for name, found in texts.items() if found}


def read_timeline(project: Path, engine: Path, spec: MotionSpec | FilmSpec) -> Timeline:
    """Read a film from its finished file where that is up to date, and from the project where it is not."""
    require_ffmpeg()
    root, film = Path.cwd(), finished_film(project)
    files = {file: file.suffix.lower() for file in inputs(project, root)}
    cues = _page_cues(spec, root)
    silent = _silent_types(spec, cues)
    sound_reason = _outdated(film, (file for file, kind in files.items() if kind not in silent))
    picture_reason = _outdated(film, (file for file, kind in files.items() if kind not in SOUND_TYPES))
    _require_sound(spec, project, sound_reason, cues)
    duration = spec.duration if isinstance(spec, MotionSpec) else spec.duration_s
    levels, sound_source = _measure_sound(spec, duration, film, sound_reason, cues)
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
        texts=_texts(spec, root, engine.parent, cues),
        beats=load_beats(beats) if beats.is_file() else Beats(),
    )
