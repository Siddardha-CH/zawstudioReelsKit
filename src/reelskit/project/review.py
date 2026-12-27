from __future__ import annotations

import math
from collections.abc import Iterable
from hashlib import file_digest
from pathlib import Path

from reelskit.delivery.footage import Clip
from reelskit.delivery.profiles import VERTICAL, Ratio
from reelskit.delivery.review_page import SCENE_TEXT_LENGTH, Check, Part, Review
from reelskit.delivery.settings import engine_file, read_json, target_platform
from reelskit.film import spec as film
from reelskit.motion import spec as motion
from reelskit.project import captions
from reelskit.project.config import check_project, film_length, warnings
from reelskit.project.loudness_target import finished_target
from reelskit.sound.loudness import NoSoundTrackError, analyse
from reelskit.standards import MAX_DURATION_S, MIN_DURATION_S

FILM_ID_LENGTH = 12
LENGTH_TOLERANCE_S = 0.25
CAPTION_GROUP_S = 1.5
APPEARANCE_S = 0.05
STEPS_S = (1, 2, 5, 10, 15, 30)
MAX_STEPS = 12


def film_id(path: Path) -> str:
    """Return a short name of the exact file, so that notes can be matched with the film they are about."""
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()[:FILM_ID_LENGTH]


def _part(number: int, start: float, end: float, text: str, appears: float) -> Part:
    """Choose the moment to show. The first frame of a scene is empty, because its text is still fading in."""
    shown = min(start + appears, (start + end) / 2)
    return Part(number, round(start, 3), round(end, 3), " ".join(text.split())[:SCENE_TEXT_LENGTH], round(shown, 2))


def _scenes(scenes: Iterable[film.Scene], duration: float) -> tuple[Part, ...]:
    return tuple(
        _part(number, scene.start, min(scene.end, duration), scene.text, max(scene.fade_s, APPEARANCE_S))
        for number, scene in enumerate(scenes, start=1)
        if scene.start < duration
    )


def _captions(items: Iterable[captions.Caption], duration: float) -> tuple[Part, ...]:
    """Join captions of single words until each group is long enough to be chosen with a click."""
    groups: list[tuple[int, captions.Caption]] = []
    for number, item in enumerate(items, start=1):
        if not 0 <= item.start < min(item.end, duration):
            continue
        end = min(item.end, duration)
        if groups and groups[-1][1].end - groups[-1][1].start < CAPTION_GROUP_S:
            first, group = groups[-1]
            groups[-1] = (first, captions.Caption(group.start, end, f"{group.text} {item.text}"))
        else:
            groups.append((number, captions.Caption(item.start, end, item.text)))
    return tuple(_part(number, group.start, group.end, group.text, APPEARANCE_S) for number, group in groups)


def steps(duration: float) -> tuple[Part, ...]:
    """Cut the film into equal steps of a round length, never more than ``MAX_STEPS``."""
    step = next((step for step in STEPS_S if duration <= step * MAX_STEPS), STEPS_S[-1])
    count = max(math.ceil(round(duration / step, 2)), 1)
    return tuple(_part(n + 1, n * step, min((n + 1) * step, duration), "", 0) for n in range(count))


def parts(project: Path, duration: float, ratio: Ratio) -> tuple[str, tuple[Part, ...]]:
    """Return the scenes of a text film, else the captions, else equal steps, with the name of one such part."""
    texts = project / "data" / captions.FILE_NAME
    path = engine_file(project)
    if path and path.name == "film.json" and (found := _scenes(film.load_spec(path, ratio).scenes, duration)):
        return "scene", found
    if texts.is_file() and (found := _captions(captions.load(texts), duration)):
        return "caption", found
    return "part", steps(duration)


def length_note(project: Path, clip: Clip) -> str | None:
    """Explain a film that is not the whole film of the project, for example a preview."""
    planned = film_length(project)
    if planned is None or abs(planned - clip.duration) <= LENGTH_TOLERANCE_S:
        return None
    return f"the film lasts {clip.duration:.1f} s and the project says {planned:g} s"


def _picture(clip: Clip, ratio: Ratio) -> Check:
    fits = clip.width * ratio.height == clip.height * ratio.width
    result = f"{clip.width} x {clip.height}, {clip.fps:.4g} frames per second"
    shape = f"vertical {ratio.name}" if ratio == VERTICAL else ratio.name
    return Check("Picture", result if fits else f"{result}, it should be {shape}", fits)


def _length(project: Path, clip: Clip) -> Check:
    note = length_note(project, clip)
    if note is None and not MIN_DURATION_S <= round(clip.duration, 1) <= MAX_DURATION_S:
        note = f"{clip.duration:.1f} s, it should be from {MIN_DURATION_S} to {MAX_DURATION_S} s"
    return Check("Length", note or f"{clip.duration:.1f} s", note is None)


def _has_planned_sound(project: Path, ratio: Ratio) -> bool:
    """Say whether the project names a sound for the film."""
    path = engine_file(project)
    if path is None:
        return False
    if path.name == "motion.json":
        return motion.load_spec(path).score is not None
    text = film.load_spec(path, ratio)
    return bool(text.sounds or text.tracks)


def _sound(project: Path, path: Path, ratio: Ratio) -> Check:
    target, planned = finished_target(project), _has_planned_sound(project, ratio)
    try:
        measured = analyse(path).integrated
    except NoSoundTrackError:
        return Check("Sound", "none, but the project has sound" if planned else "none, as planned", not planned)
    if math.isinf(measured):
        return Check("Sound", "the sound track is silent", False)
    result = f"loudness {measured:.1f} LUFS, the target is {round(target.lufs, 1):g} LUFS"
    return Check("Sound", result, target.met_by(measured))


def _file_size(project: Path, path: Path) -> Check:
    platform = target_platform(read_json(project / "data" / "reel.json"))
    megabytes = path.stat().st_size / 1e6
    limit = platform.max_megabytes
    result = f"{megabytes:.1f} MB, " + ("no stated limit" if limit is None else f"the limit is {limit} MB")
    return Check("File size", result, limit is None or megabytes <= limit)


def _files(problems: list[str], remarks: list[str]) -> Check:
    """Only count the messages. They are for the author, and a path can hold the name of another client."""
    if problems:
        return Check("Project files", f"problems: {len(problems)}, the author of the film has the list", False)
    hints = f", hints for the author of the film: {len(remarks)}" if remarks else ""
    return Check("Project files", f"no problems{hints}", True)


def collect(project: Path, name: str, path: Path, clip: Clip, ratio: Ratio) -> tuple[Review, list[str]]:
    """Return the contents of the page and everything the maker of the film should know before sending it."""
    problems = check_project(project, ratio)
    remarks = [] if problems else warnings(project, ratio)
    note = length_note(project, clip)
    kind, items = ("part", steps(clip.duration)) if note else parts(project, clip.duration, ratio)
    checks = (
        _picture(clip, ratio),
        _length(project, clip),
        _sound(project, path, ratio),
        _file_size(project, path),
        _files(problems, remarks),
    )
    return Review(name, film_id(path), kind, items, checks), problems + remarks
