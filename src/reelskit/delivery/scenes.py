"""Splits recordings into scenes, at the places where the whole picture changes from one frame to the next."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from reelskit import progress
from reelskit.delivery.recording import Recording
from reelskit.delivery.video_input import video_input
from reelskit.motion.render import packages_fix
from reelskit.standards import MIN_SCENE_S

ANALYSIS_WIDTH = 180
TIME_DIGITS = 3
MICROSECONDS = 1_000_000
CUT_MARK = "lavfi.scd.time="
_FRAME = re.compile(r"frame:\d+\s+pts:(-?\d+)")


@dataclass(frozen=True, slots=True)
class Scene:
    """Part of a recording between two cuts. ``number`` counts through all recordings of a project."""

    number: int
    file: str
    start: float
    end: float


def _lines(command: Sequence[str]) -> Iterator[str]:
    """Run ffmpeg and give its output while it works. A reader that stops early also stops ffmpeg."""
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8"
        )
        assert process.stdout is not None
        try:
            yield from process.stdout
            process.wait()
        finally:
            process.kill()
            process.stdout.close()
            process.wait()
        if process.returncode != 0:
            errors.seek(0)
            reasons = errors.read().decode("utf-8", "replace").strip().splitlines()
            raise ValueError(f"ffmpeg cannot read its pictures, {reasons[-1] if reasons else 'without a reason'}")


def _changes(lines: Iterable[str]) -> Iterator[float]:
    """Give the time of each marked frame. Whole microseconds are exact, some ffmpeg versions round long times."""
    second = 0.0
    for line in lines:
        if frame := _FRAME.match(line):
            second = int(frame[1]) / MICROSECONDS
            progress.advance()
        elif line.startswith(CUT_MARK):
            yield second


def find_cuts(recording: Recording, threshold: float) -> list[float]:
    """Return the time of every first frame of a new scene. The pictures are compared small, which is fast."""
    small = f"settb=1/{MICROSECONDS},scale={ANALYSIS_WIDTH}:-2"
    filters = f"{small},scdet=threshold={threshold:g},metadata=print:file=-:direct=1"
    source = ["ffmpeg", "-v", "error", *video_input(recording.file), "-map", "0:V:0", "-vf", filters]
    progress.start(f"scenes of {recording.file.name}", round(recording.duration * recording.rate))
    return list(_changes(_lines([*source, "-fps_mode", "passthrough", "-f", "null", "-"])))


def _picture_delay(file: Path) -> float:
    """Return how long a file plays before its first picture. PySceneDetect counts its times from that picture."""
    entries = ("-select_streams", "V:0", "-show_entries", "format=start_time:stream=start_time", "-of", "json")
    result = subprocess.run(["ffprobe", "-v", "error", *entries, *video_input(file)], capture_output=True, check=True)
    answer = json.loads(result.stdout)
    picture, whole = (float(part.get("start_time", 0)) for part in (answer["streams"][0], answer["format"]))
    return picture - whole


def find_cuts_with_scenedetect(recording: Recording) -> list[float]:
    """Let PySceneDetect find the cuts. Its adaptive detector compares each change with the ones around it."""
    try:
        from scenedetect import AdaptiveDetector, VideoOpenFailure, detect
    except ImportError:
        raise RuntimeError(f"missing package: scenedetect. Run: {packages_fix('scenes')}") from None
    progress.start(f"scenes of {recording.file.name}")
    delay = _picture_delay(recording.file)
    try:
        scenes = detect(str(recording.file), AdaptiveDetector(min_scene_len=MIN_SCENE_S), start_in_scene=True)
    except VideoOpenFailure:
        raise ValueError("PySceneDetect cannot open it, try again with --detector ffmpeg") from None
    return [float(start.seconds) + delay for start, _ in scenes[1:]]


def split(cuts: Iterable[float], duration: float) -> list[tuple[float, float]]:
    """Return the start and the end of every scene. A cut next to another one or to the end makes no scene."""
    borders = [0.0]
    for cut in cuts:
        if cut - borders[-1] >= MIN_SCENE_S and duration - cut >= MIN_SCENE_S:
            borders.append(cut)
    return [(round(start, TIME_DIGITS), round(end, TIME_DIGITS)) for start, end in pairwise([*borders, duration])]
