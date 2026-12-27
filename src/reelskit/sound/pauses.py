"""Finds the pauses of a person who speaks, with a limit that follows the voice and the noise of the recording."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import inf
from pathlib import Path

from reelskit.delivery.runner import run_ffmpeg
from reelskit.delivery.video_input import sound_input
from reelskit.sound.levels import STEPS_PER_S, Levels, parse_levels, silences
from reelskit.standards import MIN_VOICE_OVER_NOISE_DB, NOISE_RESERVE_DB, PAUSE_BELOW_VOICE_DB

RATE = 48_000
RUMBLE_HZ = 100
DIGITAL_SILENCE_DB = -90.0
VOICE_SHARE = 0.9
STEADY_DB = 12.0

type Span = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Pauses:
    """What is quiet in a recording. ``quietest`` is the level of its quietest place and explains an empty result."""

    limit: float
    quietest: float
    spans: tuple[Span, ...]


def measure(recording: Path, duration: float) -> Levels:
    """Read the peak of every 10 ms, without the rumble of wind and traffic that is far below a voice."""
    filters = (
        f"aresample={RATE}:async=1:first_pts=0",
        "aformat=sample_fmts=fltp",
        f"highpass=f={RUMBLE_HZ}",
        f"asetnsamples=n={RATE // STEPS_PER_S}:p=0",
        "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level",
        "ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-",
    )
    output = run_ffmpeg(*sound_input(recording), "-map", "0:a:0", "-af", ",".join(filters), "-f", "null", "-")
    return parse_levels(output.decode("utf-8", "replace"), duration)


def _windows(peaks: Sequence[float], shortest: float) -> list[Sequence[float]]:
    size = max(1, round(shortest * STEPS_PER_S))
    return [peaks[first : first + size] for first in range(0, max(1, len(peaks) - size + 1), max(1, size // 4))]


def find_limit(peaks: Sequence[float], shortest: float) -> float | None:
    """Return the level under which a recording is quiet, or None when it holds nothing but silence.

    The limit lies far under the loud parts of the voice. Where steady noise is louder than that, the limit lies just
    above the noise, but only when the voice is still clearly louder. Otherwise the ends of words would count as noise.
    """
    heard = sorted(peak for peak in peaks if peak > DIGITAL_SILENCE_DB)
    if not heard:
        return None
    voice = heard[int(len(heard) * VOICE_SHARE)]
    steady = [max(part) for part in _windows(peaks, shortest) if max(part) - min(part) <= STEADY_DB]
    above_noise = min(steady, default=-inf) + NOISE_RESERVE_DB
    limit = voice - PAUSE_BELOW_VOICE_DB
    return round(above_noise if limit < above_noise <= voice - MIN_VOICE_OVER_NOISE_DB else limit, 1)


def find(levels: Levels, limit: float, shortest: float, margin: float) -> Pauses:
    """Return what can go from every pause of at least ``shortest`` seconds.

    ``margin`` seconds of the pause stay next to the voice. Nothing stays at the start and the end of the recording.
    """
    end = len(levels.peaks) / STEPS_PER_S
    spans = [
        (place.start + margin if place.start else 0.0, place.end - margin if place.end < end else inf)
        for place in silences(levels, limit, shortest)
    ]
    quietest = max(min(map(max, _windows(levels.peaks, shortest))), DIGITAL_SILENCE_DB)
    return Pauses(limit, quietest, tuple((round(start, 3), round(stop, 3)) for start, stop in spans))
