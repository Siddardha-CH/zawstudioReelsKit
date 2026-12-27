from __future__ import annotations

import argparse
import shutil
from collections.abc import Sequence
from itertools import count
from pathlib import Path

from reelskit.cli import console
from reelskit.cli.arguments import Commands
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.footage import find_videos
from reelskit.delivery.output import replacing
from reelskit.delivery.recording import Recording, file_comment, read_recording
from reelskit.delivery.scenes import Scene, find_cuts, find_cuts_with_scenedetect, split
from reelskit.film.clips import PROGRAMS
from reelskit.project.captions import clock
from reelskit.project.cut_list import Cut, to_text
from reelskit.project.scene_sheet import save_sheets

THRESHOLD, MAX_THRESHOLD = 10.0, 100.0
FFMPEG, SCENEDETECT = "ffmpeg", "scenedetect"
HEADERS = ("recording", "length", "scenes")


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


def _show(recordings: dict[str, Recording], scenes: Sequence[Scene], sheets: dict[Path, tuple[Scene, ...]]) -> None:
    rows = []
    for name, recording in recordings.items():
        numbers = [scene.number for scene in scenes if scene.file == name]
        shown = f"{numbers[0]}" if len(numbers) == 1 else f"{numbers[0]} to {numbers[-1]}"
        rows.append((name, clock(recording.duration), shown))
    places = [
        {"number": scene.number, "file": scene.file, "from": scene.start, "to": scene.end, "sheet": sheet}
        for sheet, page in sheets.items()
        for scene in page
    ]
    console.show(console.table(HEADERS, rows), scenes=places)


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
        sheets = save_sheets(scenes, shown, folder, f"Scenes of {project.resolve().name}")
    _show(shown, scenes, sheets)
    parts = [Cut(scene.file, scene.start, scene.end, note=f"scene {scene.number}") for scene in scenes]
    listed = folder / "scenes.json"
    with replacing(listed) as unfinished:
        unfinished.write_text(to_text(parts), encoding="utf-8", newline="\n")
    for sheet in sheets:
        console.success(f"contact sheet saved: {sheet}")
    console.success(f"{len(scenes)} {'scene' if len(scenes) == 1 else 'scenes'} saved: {listed}")
    console.show("Copy the scenes that you want to data/cuts.json, `reels cut` joins them to one clip.")
    return 0


def register(commands: Commands) -> None:
    footage = commands.add_parser("footage", help="split recordings into scenes and save a contact sheet of them")
    footage.add_argument("project_dir", type=Path, help="project folder with your recordings in video/")
    footage.add_argument(
        "--threshold", type=float, help=f"change of the picture that makes a cut, up to 100 (default: {THRESHOLD:g})"
    )
    footage.add_argument(
        "--detector", choices=(FFMPEG, SCENEDETECT), default=FFMPEG, help="scenedetect needs the package PySceneDetect"
    )
    footage.set_defaults(handler=_footage)
