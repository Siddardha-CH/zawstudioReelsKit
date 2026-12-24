from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from reelskit.standards import LOUDNESS_TOLERANCE_LU, TARGET_LUFS

TRUE_PEAK_DB = -1.5
LOUDNESS_RANGE_LU = 11.0
_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}")
_AUDIO_STREAM = re.compile(r"^\s*Stream #\d+:\d+.*: Audio:", re.MULTILINE)


class NoSoundTrackError(ValueError):
    """The file can be read, but it has nothing to measure."""


@dataclass(frozen=True, slots=True)
class Loudness:
    """Result of the loudnorm analysis. Silence has an integrated loudness of minus infinity."""

    integrated: float
    peak: float
    spread: float
    threshold: float
    offset: float


def parse_loudnorm_output(output: str) -> Loudness:
    """Read the JSON printed by the loudnorm filter."""
    blocks = _LOUDNORM_JSON.findall(output)
    if not blocks:
        raise ValueError("ffmpeg printed no loudnorm result")
    names = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    values = json.loads(blocks[-1])
    return Loudness(*(float(values[name]) for name in names))


def loudnorm(target: float = TARGET_LUFS) -> str:
    return f"loudnorm=I={target:g}:TP={TRUE_PEAK_DB:g}:LRA={LOUDNESS_RANGE_LU:g}"


def loudnorm_after(measured: Loudness, target: float) -> str:
    """Level a measured track with one constant gain, so its dynamics stay as they are."""
    spread = min(max(LOUDNESS_RANGE_LU, measured.spread), 50)
    return (
        f"loudnorm=I={target:g}:TP={TRUE_PEAK_DB:g}:LRA={spread:g}:linear=true:measured_I={measured.integrated:g}"
        f":measured_TP={measured.peak:g}:measured_LRA={measured.spread:g}:measured_thresh={measured.threshold:g}"
        f":offset={measured.offset:g}"
    )


def analyse(path: Path, *filters: str, target: float = TARGET_LUFS) -> Loudness:
    """Measure a media file after optional audio filters."""
    if not path.is_file():
        raise FileNotFoundError(f"the file does not exist: {path}")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH. Install it and try again.")
    chain = ",".join([*filters, f"{loudnorm(target)}:print_format=json"])
    command = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", chain, "-f", "null", "-"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        if "Input #0" in result.stderr and not _AUDIO_STREAM.search(result.stderr):
            raise NoSoundTrackError(f"the file has no sound track: {path.name}")
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-400:]}")
    return parse_loudnorm_output(result.stderr)


def measure_integrated_lufs(path: Path) -> float:
    return analyse(path).integrated


def within_target(lufs: float, target: float = TARGET_LUFS, tolerance: float = LOUDNESS_TOLERANCE_LU) -> bool:
    return abs(lufs - target) <= tolerance
