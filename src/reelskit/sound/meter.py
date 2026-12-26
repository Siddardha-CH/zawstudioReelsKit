from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path

from reelskit.sound.loudness import SILENCE_LUFS, run_filters

STEP_S = 0.1
MOMENTARY_S = 0.4
SHORT_TERM_S = 3.0
NOTICEABLE_LU = 1.0
RANGE_MOMENTS = 5
RANGE_S = SHORT_TERM_S + (RANGE_MOMENTS - 1) * STEP_S
_MOMENT_STEPS = round(SHORT_TERM_S / STEP_S)
_METER = "ebur128=peak=true:metadata=1,ametadata=mode=print:file=-"
_STEP = re.compile(
    r"pts_time:(\S+)\s+lavfi\.r128\.M=\S+\s+lavfi\.r128\.S=(\S+)\s+lavfi\.r128\.I=(\S+)\s+lavfi\.r128\.LRA=(\S+)"
)
_TRUE_PEAK = re.compile(r"True peak:\s+Peak:\s+(\S+) dBFS")


class NoLoudnessError(ValueError):
    """The sound can be read, but it is silent or too short to measure."""


@dataclass(frozen=True, slots=True)
class Moment:
    """Three seconds of sound with their short-term loudness, which is never below the level of silence."""

    start: float
    lufs: float

    @property
    def end(self) -> float:
        return self.start + SHORT_TERM_S

    @property
    def silent(self) -> bool:
        return self.lufs <= SILENCE_LUFS

    def overlaps(self, other: Moment) -> bool:
        return round(abs(self.start - other.start), 1) < SHORT_TERM_S


@dataclass(frozen=True, slots=True)
class SoundLevels:
    """Levels of a whole file. A moment starts every 0.1 s, and a short file has no range and no moments."""

    integrated: float
    peak: float
    spread: float | None
    moments: tuple[Moment, ...]


def measure(path: Path) -> SoundLevels:
    """Measure a media file with one pass of the ebur128 filter."""
    result = run_filters(path, _METER)
    return parse_meter_output(result.stdout, result.stderr, path.name)


def parse_meter_output(values: str, summary: str, name: str) -> SoundLevels:
    """Read the values that the filter gives every 0.1 s, and the true peak from its summary."""
    peaks = _TRUE_PEAK.findall(summary)
    if not peaks:
        raise ValueError("ffmpeg printed no ebur128 result")
    steps = [tuple(map(float, step)) for step in _STEP.findall(values)]
    if len(steps) * STEP_S < MOMENTARY_S:
        raise NoLoudnessError(f"the sound track is shorter than {MOMENTARY_S:g} seconds, too short to measure: {name}")
    _, _, integrated, spread = steps[-1]
    if integrated <= SILENCE_LUFS:
        raise NoLoudnessError(f"the sound track is silent: {name}")
    moments = _moments(steps)
    has_range = sum(not moment.silent for moment in moments) >= RANGE_MOMENTS
    return SoundLevels(integrated, float(peaks[-1]), spread if has_range else None, moments)


def _moments(steps: Sequence[tuple[float, ...]]) -> tuple[Moment, ...]:
    """Return every full window. The filter gives its level in the last step, and ffmpeg 7 writes silence as nan."""
    first = steps[0][0]
    windows = [(step[0] + STEP_S - SHORT_TERM_S, step[1]) for step in steps]
    return tuple(
        Moment(max(0.0, round(start, 1)), level if level > SILENCE_LUFS else SILENCE_LUFS)
        for start, level in windows
        if round(start - first, 3) >= 0
    )


def loudest_and_quietest(moments: Sequence[Moment]) -> tuple[list[Moment], list[Moment]]:
    """Return up to two moments of each kind that do not overlap, or none when the whole sound is equally loud."""
    levels = [moment.lufs for moment in moments]
    if not levels or max(levels) - min(levels) < NOTICEABLE_LU:
        return [], []
    mirrored = [-level for level in levels]
    first = levels.index(max(levels))
    quieter = [index for index in range(len(levels)) if levels[first] - levels[index] >= NOTICEABLE_LU]
    quietest = _highest(mirrored, quieter, [first])
    loudest = [first, *_next_highest(levels, first, quietest)]
    if quietest:
        quietest += _next_highest(mirrored, quietest[0], loudest)
    return [moments[index] for index in loudest], [moments[index] for index in quietest]


def _next_highest(levels: Sequence[float], first: int, others: Sequence[int]) -> list[int]:
    """Return the highest place behind a dip, so one long loud part is not listed twice.

    It has to be higher than the other kind of moments, so the second loudest is never below the second quietest.
    """
    dips = _lowest_between(levels, first)
    limit = max((levels[index] for index in others), default=min(levels))
    places = [index for index, level in enumerate(levels) if level > limit and level - dips[index] >= NOTICEABLE_LU]
    return _highest(levels, places, [first, *others])


def _highest(levels: Sequence[float], places: Sequence[int], taken: Sequence[int]) -> list[int]:
    """Return the highest of the places whose window does not overlap a taken one, if there is any."""
    free = [index for index in places if all(abs(index - other) >= _MOMENT_STEPS for other in taken)]
    return [max(free, key=levels.__getitem__)] if free else []


def _lowest_between(levels: Sequence[float], place: int) -> list[float]:
    """Return for every index the lowest level on the way to the place."""
    before = list(accumulate(levels[place::-1], min))[:0:-1]
    return [*before, *accumulate(levels[place:], min)]
