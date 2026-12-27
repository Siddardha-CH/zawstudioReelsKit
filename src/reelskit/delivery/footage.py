from __future__ import annotations

import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any

from reelskit.delivery.frame_rate import RATE_ENTRIES, changing_rate
from reelskit.delivery.loop_preview import is_loop_preview
from reelskit.delivery.profiles import Ratio
from reelskit.delivery.video_input import is_turned, video_input

VIDEO_SUFFIXES = frozenset({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"})
HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})
ANALYSIS_S = 6
PAUSE_S = 0.125
MIN_UPDATES = 8
REPEAT_RATIO = 0.25
STILL_LUMA = 0.003
ANALYSIS_WIDTH = 1280
_FRAME = re.compile(r"pts_time:(\S+)\s+lavfi\.signalstats\.YDIF=(\S+)")


class UnusableClipError(RuntimeError):
    """Something is wrong with one clip, not with ffmpeg. The message is the reason, without the name."""


@dataclass(frozen=True, slots=True)
class Clip:
    """Source recording. ``motion_fps`` counts only new pictures and is None for a nearly still clip.

    ``changing_fps`` is the usual rate of a clip with a changing frame rate, and None when the clip keeps one rate.
    """

    name: str
    width: int
    height: int
    duration: float
    fps: float
    motion_fps: float | None
    changing_fps: float | None = None
    is_hdr: bool = False

    @property
    def real_fps(self) -> float:
        if self.changing_fps is not None:
            return self.changing_fps
        return self.fps if self.motion_fps is None else min(self.fps, self.motion_fps)

    @property
    def repeats_frames(self) -> bool:
        return self.changing_fps is None and self.real_fps < self.fps * 0.8

    def cropped_width(self, ratio: Ratio) -> int:
        """Return the width in pixels that is left when the clip fills a film of this shape."""
        return min(self.width, round(self.height * ratio.width / ratio.height))


@dataclass(frozen=True, slots=True)
class Footage:
    """Recordings of one folder. ``skipped`` has a line about each one that cannot be used."""

    clips: tuple[Clip, ...] = ()
    skipped: tuple[str, ...] = ()

    @property
    def warnings(self) -> tuple[str, ...]:
        if self.clips or not self.skipped:
            return self.skipped
        return (*self.skipped, "no clip can be used, so the recommendation is the same as without footage")


def measure_motion(frames: list[tuple[float, float]]) -> float | None:
    """Estimate how many new pictures per second a clip shows.

    Each item holds a time and the mean luma change since the previous frame. A frame counts as a repeat when it changes
    far less than its neighbours, which exposes 30 fps footage stored as 60 fps. Pauses are left out.
    """
    changes = [change for _, change in frames]
    updates = [
        time
        for index, (time, change) in enumerate(frames)
        if index and change > max(STILL_LUMA, REPEAT_RATIO * max(changes[max(index - 2, 1) : index + 3]))
    ]
    gaps = [after - before for before, after in pairwise(updates)]
    active = [gap for gap in gaps if 0 < gap <= PAUSE_S]
    return len(active) / sum(active) if len(active) >= MIN_UPDATES else None


def _run(command: list[str], failure: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise UnusableClipError(failure)
    return result


def _motion_fps(path: Path, duration: float) -> float | None:
    start = max(0.0, (duration - ANALYSIS_S) / 2)
    command = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", str(ANALYSIS_S), *video_input(path), "-an"]
    filters = f"scale='min({ANALYSIS_WIDTH},iw)':-2,signalstats,metadata=print:key=lavfi.signalstats.YDIF:file=-"
    command += ["-vf", filters, "-fps_mode", "passthrough", "-f", "null", "-"]
    result = _run(command, "ffmpeg cannot decode it, so it is damaged or in a format that this ffmpeg does not know")
    try:
        frames = [(float(time), float(change)) for time, change in _FRAME.findall(result.stdout)]
    except ValueError as error:
        raise UnusableClipError("its frames have no time") from error
    if not frames and result.stderr.strip():
        raise UnusableClipError("its middle cannot be read, so it is damaged or not fully copied")
    return measure_motion(frames)


def _require_content(path: Path) -> None:
    try:
        with path.open("rb") as file:
            empty = not file.read(1)
    except OSError as error:
        raise UnusableClipError(f"it cannot be opened: {error.strerror}") from error
    if empty:
        raise UnusableClipError("the file is empty")


def _picture_facts(answer: Any) -> tuple[int, int, float, float]:
    """Return width, height, frame rate and duration from the answer of ffprobe, 0 for each missing number."""
    if not answer.get("streams"):
        raise UnusableClipError("it has no video stream")
    stream = answer["streams"][0]
    width, height = int(stream.get("width", 0)), int(stream.get("height", 0))
    if is_turned(stream):
        width, height = height, width
    numerator, denominator = map(int, stream.get("avg_frame_rate", "0/0").split("/"))
    fps = float(Fraction(numerator, denominator)) if denominator else 0.0
    return width, height, fps, float(answer.get("format", {}).get("duration", 0))


def probe(path: Path) -> Clip:
    """Read the size and frame rate of a clip and measure its real motion."""
    _require_content(path)
    entries = f"stream=width,height,color_transfer,{RATE_ENTRIES}:stream_side_data=rotation:format=duration,format_name"
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries, "-of", "json"]
    result = _run([*command, *video_input(path)], "it is damaged, not fully copied or not a video")
    try:
        answer = json.loads(result.stdout)
        width, height, fps, duration = _picture_facts(answer)
    except (AttributeError, LookupError, TypeError, ValueError) as error:
        raise UnusableClipError("ffprobe gives an answer that cannot be read") from error
    required = {"picture size": min(width, height), "frame rate": fps, "duration": duration}
    if missing := [name for name, value in required.items() if not value > 0]:
        raise UnusableClipError(f"the file does not state its {' and '.join(missing)}")
    stream = answer["streams"][0]
    changing_fps = changing_rate(path, stream, answer["format"].get("format_name", ""))
    is_hdr = stream.get("color_transfer") in HDR_TRANSFERS
    return Clip(path.name, width, height, duration, fps, _motion_fps(path, duration), changing_fps, is_hdr)


def _try_probe(path: Path) -> Clip | UnusableClipError:
    try:
        return probe(path)
    except UnusableClipError as error:
        return error


def find_videos(folder: Path) -> list[Path]:
    """Return the recordings in a folder and its subfolders, without hidden ones and without previews of a loop.

    A folder can hold links to other folders. Each folder is read once, so links in a circle come to an end.
    """
    found: list[Path] = []
    seen: set[Path] = set()
    for place, folders, names in folder.walk(follow_symlinks=True):
        if (real := place.resolve()) in seen:
            folders.clear()
            continue
        seen.add(real)
        folders[:] = sorted(name for name in folders if not name.startswith("."))
        found += [place / name for name in names if not name.startswith(".")]
    return sorted(path for path in found if path.suffix.lower() in VIDEO_SUFFIXES and not is_loop_preview(path))


def scan(folder: Path) -> Footage:
    """Analyse every recording in a folder. The middle seconds of each clip stand for the whole clip."""
    paths = find_videos(folder)
    if not paths:
        return Footage()
    if missing := [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH, so the footage cannot be analysed")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(zip(paths, pool.map(_try_probe, paths), strict=True))
    return Footage(
        tuple(result for _, result in results if isinstance(result, Clip)),
        tuple(
            f"{path.relative_to(folder.parent).as_posix()} is left out of the recommendation: {result}"
            for path, result in results
            if isinstance(result, UnusableClipError)
        ),
    )
