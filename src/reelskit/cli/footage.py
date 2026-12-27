from __future__ import annotations

import argparse
import shutil
from collections.abc import Iterable, Mapping, Sequence
from itertools import count
from pathlib import Path
from typing import Any

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.footage import find_videos
from reelskit.delivery.output import replacing
from reelskit.delivery.recording import Recording, file_comment, read_recording
from reelskit.delivery.scene_grades import GradedScene, grade_scenes
from reelskit.delivery.scene_measures import Measures
from reelskit.delivery.scenes import Scene, find_cuts, find_cuts_with_scenedetect, split
from reelskit.film.clips import PROGRAMS
from reelskit.project.captions import clock
from reelskit.project.cut_list import Cut, to_text
from reelskit.project.scene_sheet import save_sheets

THRESHOLD, MAX_THRESHOLD = 10.0, 100.0
FFMPEG, SCENEDETECT = "ffmpeg", "scenedetect"
HEADERS = ("recording", "length", "scenes")
GRADE_HEADERS = ("scene", "grade", "recording", "from", "why")


def _threshold(args: argparse.Namespace) -> float:
    if args.threshold is None:
        return THRESHOLD
    if args.detector == SCENEDETECT:
        raise ValueError(f"--threshold belongs to the detector {FFMPEG}, leave it out with --detector {SCENEDETECT}")
    if not 0 < args.threshold <= MAX_THRESHOLD:
        raise ValueError(f"--threshold must be above 0 and at most {MAX_THRESHOLD:g}, not {args.threshold:g}")
    return float(args.threshold)


def _leave_out(name: str, reason: ValueError) -> None:
    console.warning(f"{name} is left out of the contact sheet ({reason})")


def _recordings(project: Path) -> dict[str, Recording]:
    """Read every video of the project that a person recorded. Clips that `reels cut` made hold the same scenes."""
    if missing := [name for name in PROGRAMS if shutil.which(name) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH, `reels footage` needs it")
    recordings = {}
    for file in find_videos(project / "video"):
        name = file.relative_to(project).as_posix()
        try:
            if file_comment(file) != MARK:
                recordings[name] = read_recording(file)
        except ValueError as error:
            _leave_out(name, error)
    return recordings


def _find_scenes(recordings: dict[str, Recording], detector: str, threshold: float) -> list[Scene]:
    numbers, scenes = count(1), []
    for name, recording in recordings.items():
        extra = detector == SCENEDETECT
        try:
            cuts = find_cuts_with_scenedetect(recording) if extra else find_cuts(recording, threshold)
        except ValueError as error:
            _leave_out(name, error)
        else:
            scenes += [Scene(next(numbers), name, *part) for part in split(cuts, recording.duration)]
    return scenes


def _recordings_table(recordings: Mapping[str, Recording], scenes: Sequence[Scene]) -> str:
    rows = []
    for name, recording in recordings.items():
        numbers = [scene.number for scene in scenes if scene.file == name]
        shown = f"{numbers[0]}" if len(numbers) == 1 else f"{numbers[0]} to {numbers[-1]}"
        rows.append((name, clock(recording.duration), shown))
    return console.table(HEADERS, rows)


def _grade_row(graded: GradedScene) -> tuple[str, ...]:
    scene, reasons = graded.scene, "; ".join(map(str, graded.flaws))
    return str(scene.number), graded.grade, scene.file, clock(scene.start), reasons


def _measured(measures: Measures) -> dict[str, float | None]:
    """Return the numbers behind a grade for programs. None is a number that this scene does not have."""
    sound = measures.sound
    numbers = {
        "dark_percent": measures.dark,
        "bright_percent": measures.bright,
        "edge_px": measures.edge,
        "shake_percent": measures.shake,
        "speech_db": sound.speech if sound else None,
        "noise_db": sound.noise if sound else None,
        "low_tones_db": sound.low if sound else None,
        "deep_tones_db": sound.deep if sound else None,
    }
    return {name: None if number is None else round(number, 2) for name, number in numbers.items()}


def _values(graded: GradedScene, sheet: Path) -> dict[str, Any]:
    scene, measures = graded.scene, graded.measures
    place = {"number": scene.number, "file": scene.file, "from": scene.start, "to": scene.end, "sheet": sheet}
    rating = {"grade": graded.grade, "reasons": [str(flaw) for flaw in graded.flaws]}
    return place | rating | {"measured": _measured(measures) if measures else None}


def _cut(graded: GradedScene) -> Cut:
    scene = graded.scene
    return Cut(scene.file, scene.start, scene.end, note=f"scene {scene.number}, {graded.summary}")


def _save_list(scenes: Sequence[GradedScene], target: Path) -> None:
    """Write the scenes in the order of the recordings, because neighbors of a good scene often belong to it."""
    parts = [_cut(graded) for graded in sorted(scenes, key=lambda graded: graded.scene.number)]
    with replacing(target) as unfinished:
        unfinished.write_text(to_text(parts), encoding="utf-8", newline="\n")


def _report(scenes: Sequence[GradedScene], sheets: Iterable[Path], listed: Path) -> None:
    if missing := [str(graded.scene.number) for graded in scenes if graded.measures is None]:
        console.warning(f"no grade for scene {', '.join(missing)}, ffmpeg cannot read the pictures")
    for sheet in sheets:
        console.success(f"contact sheet saved: {sheet}")
    console.success(f"{len(scenes)} {'scene' if len(scenes) == 1 else 'scenes'} saved: {listed}")
    console.show(
        "The grades rate the picture and the sound, not the content. Look at the contact sheet before you choose."
    )
    console.show("Copy the scenes that you want to data/cuts.json, `reels cut` joins them to one clip.")


def _footage(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    if not (project / "data").is_dir():
        raise FileNotFoundError(f"no such project: {project}")
    threshold = _threshold(args)
    recordings = _recordings(project)
    folder = project / "out" / "footage"
    with console.progress():
        scenes = _find_scenes(recordings, args.detector, threshold)
        if not scenes:
            raise FileNotFoundError(f"no recording to show in {project / 'video'}, copy your videos to this folder")
        shown = {scene.file: recordings[scene.file] for scene in scenes}
        graded = grade_scenes(scenes, shown)
        sheets = save_sheets(graded, shown, folder, f"Scenes of {project.resolve().name}")
    values = [_values(scene, sheet) for sheet, page in sheets.items() for scene in page]
    grades = console.table(GRADE_HEADERS, [_grade_row(scene) for scene in graded])
    console.show(f"{_recordings_table(shown, scenes)}\n\n{grades}\n", scenes=values)
    listed = folder / "scenes.json"
    _save_list(graded, listed)
    _report(graded, sheets, listed)
    return 0


def register(commands: Commands) -> None:
    footage = commands.add_parser("footage", help="split recordings into scenes, grade them and save a contact sheet")
    footage.add_argument("project_dir", type=Path, help="project folder with your recordings in video/")
    footage.add_argument(
        "--threshold", type=float, help=f"change of the picture that makes a cut, up to 100 (default: {THRESHOLD:g})"
    )
    footage.add_argument(
        "--detector", choices=(FFMPEG, SCENEDETECT), default=FFMPEG, help="scenedetect needs the package PySceneDetect"
    )
    footage.set_defaults(handler=_footage)
