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

VIDEO_SUFFIXES = frozenset({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"})
ANALYSIS_S = 6
PAUSE_S = 0.125
MIN_UPDATES = 8
REPEAT_RATIO = 0.25
STILL_LUMA = 0.003
ANALYSIS_WIDTH = 1280
_FRAME = re.compile(r"pts_time:(\S+)\s+lavfi\.signalstats\.YDIF=(\S+)")


@dataclass(frozen=True, slots=True)
class Clip:
    """Source recording. ``motion_fps`` counts only new pictures and is None for a nearly still clip."""

    name: str
    width: int
    height: int
    duration: float
    fps: float
    motion_fps: float | None

    @property
    def real_fps(self) -> float:
        return self.fps if self.motion_fps is None else min(self.fps, self.motion_fps)

    @property
    def repeats_frames(self) -> bool:
        return self.real_fps < self.fps * 0.8

    @property
    def reel_width(self) -> int:
        """Width in pixels left after a full-height 9:16 crop."""
        return min(self.width, round(self.height * 9 / 16))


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


def _run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()[-400:]}")
    return result.stdout


def _motion_fps(path: Path, duration: float) -> float | None:
    start = max(0.0, (duration - ANALYSIS_S) / 2)
    command = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", str(ANALYSIS_S), "-i", str(path), "-an"]
    filters = f"scale='min({ANALYSIS_WIDTH},iw)':-2,signalstats,metadata=print:key=lavfi.signalstats.YDIF:file=-"
    command += ["-vf", filters, "-fps_mode", "passthrough", "-f", "null", "-"]
    return measure_motion([(float(time), float(change)) for time, change in _FRAME.findall(_run(command))])


def probe(path: Path) -> Clip:
    """Read the size and frame rate of a clip and measure its real motion."""
    entries = "stream=width,height,avg_frame_rate:stream_side_data=rotation:format=duration"
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries, "-of", "json", str(path)]
    data = json.loads(_run(command))
    if not data.get("streams"):
        raise RuntimeError(f"no video stream in {path}")
    stream = data["streams"][0]
    width, height = int(stream["width"]), int(stream["height"])
    if any(abs(int(item.get("rotation", 0))) % 180 == 90 for item in stream.get("side_data_list", ())):
        width, height = height, width
    duration = float(data["format"].get("duration", 0))
    numerator, denominator = map(int, stream["avg_frame_rate"].split("/"))
    fps = float(Fraction(numerator, denominator)) if denominator else 0.0
    return Clip(path.name, width, height, duration, fps, _motion_fps(path, duration))


def _probe_or_reason(path: Path) -> Clip | str:
    try:
        return probe(path)
    except (RuntimeError, ValueError, KeyError) as error:
        return " ".join(str(error).split())


def scan(folder: Path, skipped: list[str] | None = None) -> list[Clip]:
    """Analyse every recording in a folder. The middle seconds of each clip stand for the whole clip.

    A clip that can't be read, because it is damaged or still being copied, is left out. Its name and the reason
    go to ``skipped`` when a list is given.
    """
    paths = sorted(path for path in folder.rglob("*") if path.suffix.lower() in VIDEO_SUFFIXES)
    if not paths:
        return []
    if missing := [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]:
        raise RuntimeError(f"{' and '.join(missing)} not found in PATH, so the footage cannot be analysed")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_probe_or_reason, paths))
    clips: list[Clip] = []
    for path, result in zip(paths, results, strict=True):
        if isinstance(result, Clip):
            clips.append(result)
        elif skipped is not None:
            name = path.relative_to(folder.parent).as_posix()
            skipped.append(f"{name} could not be read and is left out of the recommendation: {result}")
    return clips
