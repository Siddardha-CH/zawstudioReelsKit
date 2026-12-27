"""Measures a sound in steps of 10 ms and finds silence, places above the peak limit and hits."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from reelskit.delivery.runner import run_ffmpeg
from reelskit.delivery.video_input import sound_input
from reelskit.sound.loudness import TRUE_PEAK_DB
from reelskit.standards import MIN_SILENCE_S, SILENCE_DB

STEPS_PER_S = 100
TRUE_PEAK_RATE = 192_000
SAME_PLACE_S = 0.5
HIT_RISE_DB = 6.0
HIT_FLOOR_DB = -35.0
HIT_REST_STEPS = 5
QUIET_DB = -60.0
_LEVEL = re.compile(r"^lavfi\.astats\.Overall\.(Peak|RMS)_level=(\S+)$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Levels:
    """True peak and average level of every step in decibels. Digital silence is minus infinity."""

    peaks: tuple[float, ...]
    averages: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Place:
    """Part of the film in seconds with the highest peak inside it."""

    start: float
    end: float
    peak: float


@dataclass(frozen=True, slots=True)
class Hit:
    """Sudden rise of the sound. ``strength`` is the rise of its amplitude, where 1 is full scale."""

    time: float
    strength: float


def amplitude(decibels: float) -> float:
    return 10 ** (decibels / 20)


def parse_levels(output: str, duration: float) -> Levels:
    """Read the values printed by the astats filter. Sound that ends before the film counts as silence."""
    steps = round(duration * STEPS_PER_S)
    found: dict[str, list[float]] = {"Peak": [], "RMS": []}
    for name, value in _LEVEL.findall(output):
        found[name].append(float(value))
    peaks, averages = (tuple((values + [-math.inf] * steps)[:steps]) for values in found.values())
    return Levels(peaks, averages)


def measure(file: Path, duration: float) -> Levels:
    """Measure a sound at four times 48 kHz, so that peaks between two samples count, as ITU-R BS.1770 asks.

    Decimal samples keep the peaks above full scale, which 16-bit samples would cut off.
    """
    filters = (
        f"aresample={TRUE_PEAK_RATE}:async=1:first_pts=0",
        "aformat=sample_fmts=fltp",
        f"asetnsamples=n={TRUE_PEAK_RATE // STEPS_PER_S}:p=0",
        "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level+RMS_level",
        "ametadata=print:file=-",
    )
    output = run_ffmpeg(*sound_input(file), "-map", "0:a:0", "-af", ",".join(filters), "-f", "null", "-")
    return parse_levels(output.decode("utf-8", "replace"), duration)


def _runs(flags: Iterable[bool]) -> list[tuple[int, int]]:
    """Return the first step and the step after the last one of every run of true values."""
    groups = (list(group) for chosen, group in groupby(enumerate(flags), key=lambda item: item[1]) if chosen)
    return [(group[0][0], group[-1][0] + 1) for group in groups]


def _place(levels: Levels, first: int, after: int) -> Place:
    return Place(first / STEPS_PER_S, after / STEPS_PER_S, max(levels.peaks[first:after]))


def silences(levels: Levels, limit: float = SILENCE_DB, shortest: float = MIN_SILENCE_S) -> list[Place]:
    runs = _runs(peak < limit for peak in levels.peaks)
    return [_place(levels, *run) for run in runs if run[1] - run[0] >= shortest * STEPS_PER_S]


def loud_places(levels: Levels) -> list[Place]:
    """Return the places above the peak limit. Places close to each other are one place."""
    joined: list[tuple[int, int]] = []
    for first, after in _runs(peak > TRUE_PEAK_DB for peak in levels.peaks):
        if joined and first - joined[-1][1] < SAME_PLACE_S * STEPS_PER_S:
            joined[-1] = (joined[-1][0], after)
        else:
            joined.append((first, after))
    return [_place(levels, *run) for run in joined]


def find_hits(averages: Sequence[float]) -> list[Hit]:
    """Find the steps where the sound jumps above the last 30 ms.

    A jump can begin near the end of a step, so its top is looked for in two steps, and the first one must hold a third
    of the jump.
    """
    levels = [max(level, QUIET_DB) for level in averages]
    hits: list[Hit] = []
    rest = 0
    for step in range(1, len(levels)):
        before, top = max(levels[max(step - 3, 0) : step]), max(levels[step : step + 2])
        rise = top - before
        if step >= rest and top >= HIT_FLOOR_DB and rise >= HIT_RISE_DB and levels[step] - before >= rise / 3:
            hits.append(Hit(step / STEPS_PER_S, amplitude(top) - amplitude(before)))
            rest = step + HIT_REST_STEPS
    return hits
