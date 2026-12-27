"""The beats of the music of a film, kept in ``data/beats.json`` in seconds of the film."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

from reelskit.delivery import settings
from reelskit.delivery.timing import require_moment
from reelskit.film.spec import MUSIC, Audio, load_spec
from reelskit.film.tracks import start_of
from reelskit.motion import spec as motion
from reelskit.motion.render import packages_fix, read_cues
from reelskit.motion.score import load_score
from reelskit.project.config import film_length
from reelskit.schema import build, read_object
from reelskit.shell import quoted
from reelskit.sound.cues import Cue

if TYPE_CHECKING:
    from reelskit.sound.beats import Beats, Curve

FILE_NAME = "beats.json"
BEATS_PER_BAR = 4
CONTEXT_S = 30.0
PACKAGES = ("numpy", "scipy")


@dataclass(frozen=True, slots=True)
class BeatFile:
    """Content of ``beats.json``. ``bars`` holds the first beat of every bar.

    ``start_s`` is the first second of the track that the film played then, and ``at`` is the second of the film when it
    started. A file written by hand may leave them out.
    """

    file: str
    bpm: float
    beats: tuple[float, ...]
    bars: tuple[float, ...]
    start_s: float | None = None
    at: float = 0

    def __post_init__(self) -> None:
        if not self.beats:
            raise ValueError("beats is empty")
        if any(later <= earlier for times in (self.beats, self.bars) for earlier, later in pairwise(times)):
            raise ValueError("the times of beats and bars must grow")


@dataclass(frozen=True, slots=True)
class Music:
    """A sound file, or the score of an animated film. The film starts it at ``at`` and skips its first ``start_s``."""

    file: str
    start_s: float = 0
    at: float = 0


@dataclass(frozen=True, slots=True)
class Found:
    """Beats of the part of the music that the film plays. ``silence_s`` is the rest of a film with a shorter track."""

    content: BeatFile
    confidence: float
    music: Music
    seconds: float
    silence_s: float


def path_of(project_dir: Path) -> Path:
    return project_dir / "data" / FILE_NAME


def load(project_dir: Path) -> BeatFile:
    path = path_of(project_dir)
    if not path.is_file():
        raise FileNotFoundError(f"no {path}, find the beats first: reels beats {quoted(project_dir)}")
    return build(BeatFile, read_object(path), path.name)


def save(project_dir: Path, content: BeatFile) -> None:
    text = json.dumps(asdict(content), ensure_ascii=False, indent=2)
    path_of(project_dir).write_text(text + "\n", encoding="utf-8")


def _music_track(project_dir: Path, path: Path) -> Music | None:
    """Return the first music in ``tracks``. A sound can follow a scene, whose start depends on the frame rate."""
    spec = load_spec(path)
    track = next((track for track in spec.tracks if track.role == MUSIC), None)
    if track is None:
        return None
    if track.scene is not None:
        spec = replace(spec, fps=settings.resolve(project_dir, settings.Choice()).fps)
    return Music(Path(track.file).as_posix(), track.start_s, start_of(track, spec))


def film_music(project_dir: Path) -> Music | None:
    """Return the sound that the film file names. A film with a separate voice keeps its music in ``music``."""
    path = settings.engine_file(project_dir)
    if path is None:
        return None
    if path.name == "motion.json":
        score = motion.load_spec(path).score
        return Music(Path(score).as_posix()) if score else None
    film = read_object(path)
    field = "music" if film.get("music") else "audio"
    if not film.get(field):
        return _music_track(project_dir, path) if film.get("tracks") else None
    audio = build(Audio, film[field], f"{path.name}: {field}")
    return Music(Path(audio.file).as_posix(), audio.start_s)


def _choose_music(project_dir: Path, file: Path | None) -> Music:
    """A named file counts from its own start, except for the track that the film already plays from a later second."""
    music = film_music(project_dir)
    if file is None:
        if music is None:
            raise ValueError(
                f"{project_dir} has no music of its own, name a file: reels beats {quoted(project_dir)} <file>"
            )
        return music
    root, path = Path.cwd().resolve(), file.resolve()
    if music is not None and (root / music.file).resolve() == path:
        return music
    return Music((path.relative_to(root) if path.is_relative_to(root) else path).as_posix())


def _page_cues(project_dir: Path) -> tuple[Cue, ...]:
    path = settings.engine_file(project_dir)
    if path is None or path.name != "motion.json":
        return ()
    return read_cues(motion.load_spec(path), Path.cwd())


def _score_sound(name: str, project_dir: Path) -> Curve:
    """Return the sound of a score. The browser opens the film page only for a score that takes its cues."""
    from reelskit.motion.score_tracks import music_of
    from reelskit.sound.beats import halved
    from reelskit.sound.mix import as_stereo

    score = load_score(Path.cwd() / name, name)
    sound = score.sound(_page_cues(project_dir) if score.takes_cues else ())
    try:
        return halved(music_of(sound) if isinstance(sound, Mapping) else as_stereo(sound))
    except (TypeError, ValueError) as error:
        raise ValueError(f"compose() in {name} returns no usable sound: {error}") from None


def _listen(music: Music, seconds: float, project_dir: Path) -> Curve:
    from reelskit.sound.beats import RATE, read_mono

    if Path(music.file).suffix.lower() == ".py":
        return _score_sound(music.file, project_dir)[: round(seconds * RATE)]
    return read_mono(Path(music.file), music.start_s, seconds)


def _bars(found: Beats, first_bar: float | None, per_bar: int) -> tuple[float, ...]:
    """Return the first beat of every bar, counted from the beat next to ``first_bar`` or guessed from the bass."""
    from reelskit.sound.beats import strongest_beat

    if first_bar is None:
        first = strongest_beat(found.accents, per_bar)
    else:
        first = min(range(len(found.times)), key=lambda index: abs(found.times[index] - first_bar))
    return found.times[first % per_bar :: per_bar]


def _require_packages() -> None:
    if missing := [name for name in PACKAGES if importlib.util.find_spec(name) is None]:
        raise RuntimeError(f"missing packages: {', '.join(missing)}. Run: {packages_fix()}")


def find(
    project_dir: Path, file: Path | None = None, first_bar: float | None = None, per_bar: int = BEATS_PER_BAR
) -> Found:
    """Find the beats of a film. For a short film, the detector also hears what the track plays after its end."""
    _require_packages()
    from reelskit.sound.beats import RATE, NoBeatError, find_beats

    length = film_length(project_dir)
    if length is None:
        raise ValueError(
            f"no length of the film in {project_dir / 'data'}, find the reason: reels check {quoted(project_dir)}"
        )
    if first_bar is not None:
        require_moment(first_bar, length)
    music = _choose_music(project_dir, file)
    played = length - music.at
    sound = _listen(music, max(played, CONTEXT_S), project_dir)
    try:
        found = find_beats(sound)
    except NoBeatError as error:
        raise NoBeatError(f"{music.file}: {error}") from None
    first = None if first_bar is None else first_bar - music.at
    beats, bars = (
        tuple(round(time + music.at, 3) for time in times if time < played)
        for times in (found.times, _bars(found, first, per_bar))
    )
    if not beats:
        raise NoBeatError(f"{music.file}: the first beat comes after the end of the film ({length:g} s)")
    content = BeatFile(music.file, round(found.bpm, 2), beats, bars, music.start_s, music.at)
    seconds = round(min(played, len(sound) / RATE), 1)
    return Found(content, found.confidence, music, seconds, round(played - seconds, 1))
