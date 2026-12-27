"""Measures the parts of a recorded sound that tell voices, a loud background and wind from each other."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median, quantiles

from reelskit.delivery.runner import run_ffmpeg
from reelskit.delivery.video_input import sound_input

RATE = 16_000
STEP_S = 0.1
SILENT_DB = -90.0
_LEVEL = re.compile(r"^lavfi\.astats\.(\d)\.RMS_level=(\S+)$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Bands:
    """Levels in decibels. ``speech`` and ``noise`` are the loud and the quiet moments from 300 to 3400 Hz.

    ``low`` is the usual level below 80 Hz, ``deep`` the one below 20 Hz, where wind is strong and music is not.
    """

    speech: float
    noise: float
    low: float
    deep: float


def _filters() -> str:
    """Split the sound into three bands. A constant offset of the samples would count as deep sound, so it goes."""
    bands = ("highpass=f=300,lowpass=f=3400", ",".join(["lowpass=f=80"] * 2), ",".join(["lowpass=f=20"] * 3))
    chains = "".join(f"[in{index}]{band}[band{index}];" for index, band in enumerate(bands))
    return (
        f"[0:a:0]aresample={RATE},aformat=sample_fmts=dblp:channel_layouts=mono,highpass=f=5,asplit=3[in0][in1][in2];"
        f"{chains}[band0][band1][band2]amerge=3,asetnsamples=n={round(RATE * STEP_S)}:p=0,"
        "astats=metadata=1:reset=1:measure_perchannel=RMS_level:measure_overall=none,ametadata=print:file=-"
    )


def _summary(speech: Sequence[float], low: Sequence[float], deep: Sequence[float]) -> Bands:
    tenths = quantiles(speech, n=10, method="inclusive")
    return Bands(tenths[-1], tenths[0], median(low), median(deep))


def measure_bands(file: Path, start: float, length: float) -> Bands | None:
    """Measure a part of a recording, or return None when it has no sound there."""
    part = ("-ss", f"{start:.3f}", "-t", f"{length:.3f}", *sound_input(file))
    output = run_ffmpeg(*part, "-filter_complex", _filters(), "-f", "null", "-").decode("utf-8", "replace")
    levels: dict[str, list[float]] = {"1": [], "2": [], "3": []}
    for band, level in _LEVEL.findall(output):
        levels[band].append(max(SILENT_DB, float(level)))
    return _summary(*levels.values()) if levels["1"] else None
