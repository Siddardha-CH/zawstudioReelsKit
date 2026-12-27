"""Beat detector after Ellis, "Beat Tracking by Dynamic Programming" (2007).

It assumes one steady tempo, which fits the short part of a track that a reel plays.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray

from reelskit.delivery.video_input import sound_input
from reelskit.sound.in_place import in_place

RATE = 24_000
HOP = 240
FRAME_S = HOP / RATE
WINDOW = 1024
LEAD = 3
CUT = 6
START = 9
NEXT_BEATS = 8
BANDS = 40
BAND_RANGE_HZ = (30.0, 10_000.0)
BASS_HZ = 200.0
COMPRESSION = 1000.0
LOUDEST_ONSETS = 0.98
SMOOTHING_S = 0.02
TREND_S = 0.5
TEMPO_RANGE = (40.0, 220.0)
COMMON_TEMPO = 120.0
TEMPO_SPREAD_OCTAVES = 0.8
LAG_STEP = 0.25
REPEATED_BEATS = 4
STEADINESS = 100.0
FAINT = 0.2
MIN_SOUND_S = 5.0
MIN_ONSET = 0.03
MIN_CONFIDENCE = 0.35

type Curve = NDArray[np.float64]


class NoBeatError(ValueError):
    """The sound can be read, but no steady beat was found in it."""


@dataclass(frozen=True, slots=True)
class Beats:
    """Beat times in seconds from the start of the sound. ``accents`` says how strongly the bass enters on each beat.

    ``confidence`` runs from 0 to 1 and says how well the sound repeats after one to four beats.
    """

    bpm: float
    times: tuple[float, ...]
    accents: tuple[float, ...]
    confidence: float


def read_mono(file: Path, start: float, seconds: float) -> Curve:
    """Decode the part of a track that begins at ``start``, cut in the same way as in a render."""
    if not file.is_file():
        raise FileNotFoundError(f"the file does not exist: {file}")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH. Install it and try again.")
    part = ",".join([*in_place(file), f"atrim=start={start:g}:duration={seconds:g}", "asetpts=PTS-STARTPTS"])
    command = ["ffmpeg", "-v", "error", *sound_input(file), "-vn", "-af", part, "-ac", "1", "-ar", str(RATE)]
    result = subprocess.run([*command, "-f", "f32le", "-"], capture_output=True, check=False)
    if result.returncode != 0:
        raise ValueError(f"cannot read any sound from {file.name}")
    if not result.stdout:
        raise ValueError(f"{file.name} has no sound after second {start:g}")
    return np.frombuffer(result.stdout, "<f4").astype(np.float64)


def halved(stereo: Curve) -> Curve:
    """Turn stereo sound with 48 000 samples per second into the mono sound that the detector takes."""
    mono: Curve = stereo[: len(stereo) // 2 * 2].reshape(-1, 4).mean(axis=1)
    return mono


def _mel(hertz: Curve) -> Curve:
    result: Curve = 2595 * np.log10(1 + hertz / 700)
    return result


def _bands() -> tuple[Curve, NDArray[np.bool_]]:
    """Return triangular filters, spaced as the ear hears pitch, and which of them belong to the bass."""
    low, high = _mel(np.array(BAND_RANGE_HZ))
    edges = np.linspace(low, high, BANDS + 2)
    bins = _mel(np.fft.rfftfreq(WINDOW, 1 / RATE))
    weights = np.clip(1 - np.abs(bins - edges[1:-1, None]) / (edges[1] - edges[0]), 0, None)
    return weights, edges[1:-1] < _mel(np.array(BASS_HZ))


def _smooth(curve: Curve, seconds: float) -> Curve:
    reach = round(3 * seconds / FRAME_S)
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) * FRAME_S / seconds) ** 2)
    result: Curve = np.convolve(np.pad(curve, reach), kernel / kernel.sum(), "valid")
    return result


def _onsets(samples: Curve) -> tuple[Curve, Curve]:
    """Return how much louder each frame is than the one before it, over all bands and over the bass.

    ``LEAD`` silent frames come first, so a hit at the very start of the sound also has a quiet frame before it.
    """
    padded = np.pad(np.asarray(samples, dtype=np.float32), (WINDOW // 2 + LEAD * HOP, WINDOW // 2))
    frames = sliding_window_view(padded, WINDOW)[::HOP] * np.hanning(WINDOW).astype(np.float32)
    weights, bass = _bands()
    energy = np.abs(np.fft.rfft(frames, axis=1)) @ weights.T
    loudest = energy.max()
    if loudest == 0:
        raise NoBeatError("the sound is silent")
    rise = np.maximum(np.diff(np.log1p(COMPRESSION * energy / loudest), axis=0), 0)
    return rise.mean(axis=1), _smooth(rise[:, bass].mean(axis=1), SMOOTHING_S)


def _strength(rise: Curve) -> Curve:
    """Keep the onsets that stand out from their surroundings. One very loud hit must not outweigh all the others."""
    smooth = _smooth(rise, SMOOTHING_S)
    peaks = np.maximum(smooth - _smooth(smooth, TREND_S), 0)
    result: Curve = np.minimum(peaks, np.quantile(peaks, LOUDEST_ONSETS))
    return result


def _repetition(strength: Curve) -> Curve:
    """Return for every shift in frames how well the onsets match themselves after it, 1 for an exact copy."""
    size = len(strength)
    matches = np.fft.irfft(np.abs(np.fft.rfft(strength - strength.mean(), 2 * size)) ** 2)[:size]
    result: Curve = matches / matches[0] * size / np.arange(size, 0, -1)
    return result


def _period(repetition: Curve) -> tuple[float, float]:
    """Return the beat in frames and its confidence.

    A beat repeats after one, two, three and four beats. The same is true for half and double tempo, so a tempo close
    to the one that people tap most often wins between them.
    """
    fastest, slowest = (60 / tempo / FRAME_S for tempo in reversed(TEMPO_RANGE))
    lags = np.arange(fastest, slowest, LAG_STEP)
    shifts = np.rint(np.outer(np.arange(1, REPEATED_BEATS + 1), lags)).astype(int)
    known = shifts < 0.75 * len(repetition)
    matches = np.where(known, repetition[np.minimum(shifts, len(repetition) - 1)], 0).sum(axis=0) / known.sum(axis=0)
    octaves = np.log2(60 / (lags * FRAME_S) / COMMON_TEMPO)
    best = int(np.argmax(matches * np.exp(-0.5 * (octaves / TEMPO_SPREAD_OCTAVES) ** 2)))
    return float(lags[best]), float(np.clip(matches[best], 0, 1))


def _track(strength: Curve, period: float) -> list[int]:
    """Choose the frames that are strong onsets and close to one beat apart."""
    gaps = np.arange(round(period / 2), round(2 * period) + 1)
    cost = STEADINESS * np.log(gaps / period) ** 2
    total, previous = strength / strength.std(), np.full(len(strength), -1)
    for frame in range(gaps[0], len(total)):
        reachable = gaps[: frame - gaps[0] + 1]
        scores = total[frame - reachable] - cost[: len(reachable)]
        best = int(np.argmax(scores))
        if scores[best] > 0:
            total[frame] += scores[best]
            previous[frame] = frame - reachable[best]
    tail = round(period)
    frame = len(total) - tail + int(np.argmax(total[-tail:]))
    beats = []
    while frame >= 0:
        beats.append(frame)
        frame = int(previous[frame])
    return beats[::-1]


def _without_faint_edges(beats: list[int], strength: Curve) -> list[int]:
    """Drop the beats before the music starts and after it ends."""
    heard = np.flatnonzero(strength[beats] > FAINT * strength.max())
    return beats[heard[0] : heard[-1] + 1]


def _with_start(beats: list[int]) -> list[int]:
    """Put a beat at the start of the sound only where the next beats expect one.

    Music that is cut between two beats starts as suddenly as a hit, so the loudness alone proves nothing there.
    """
    later = beats[1:] if beats[0] <= START else beats
    near = later[:NEXT_BEATS]
    first = round(np.polyfit(np.arange(1, len(near) + 1), near, 1)[1])
    return [max(first, 0), *later] if -1 <= first <= START + 2 else later


def _second(frame: int) -> float:
    """Return the time of a hit. It got louder between two frames, and the window hears a hit one frame early."""
    return round((frame + 1.5 - LEAD) * FRAME_S, 3) if frame >= LEAD else 0.0


def find_beats(samples: Curve) -> Beats:
    """Find the beats of mono sound with ``RATE`` samples per second."""
    seconds = len(samples) / RATE
    if seconds < MIN_SOUND_S:
        raise NoBeatError(f"it has only {seconds:.1f} s of sound, and a beat needs at least {MIN_SOUND_S:g} s")
    rise, bass = _onsets(samples)
    strength = _strength(rise)
    if strength.max() < MIN_ONSET:
        raise NoBeatError("no clear beat, the sound has no hits that stand out")
    period, confidence = _period(_repetition(strength))
    if confidence < MIN_CONFIDENCE:
        raise NoBeatError(f"no clear beat (confidence {confidence:.2f}, it needs {MIN_CONFIDENCE:g})")
    starts_at_once = strength[: START + 1].max() > FAINT * strength.max()
    strength[:CUT] = 0
    beats = _without_faint_edges(_track(strength, period), strength)
    if starts_at_once:
        beats = _with_start(beats)
    spacing = np.polyfit(np.arange(len(beats)), beats, 1)[0] * FRAME_S
    times = tuple(map(_second, beats))
    return Beats(float(60 / spacing), times, tuple(map(float, bass[beats])), confidence)


def strongest_beat(accents: tuple[float, ...], per_bar: int) -> int:
    """Guess the first beat of the first full bar. Through all bars, the bass is the strongest there."""
    return int(np.argmax([np.mean(accents[start::per_bar]) for start in range(min(per_bar, len(accents)))]))
