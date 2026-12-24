from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from reelskit.sound.synth import SR, Audio, decay, filtered, noise, stereo, timebase


class Bus:
    """Stereo track of fixed length that sounds are mixed into by time."""

    def __init__(self, duration: float) -> None:
        self.data: Audio = np.zeros((int(duration * SR), 2))

    def add(self, sound: Audio, at: float, gain: float = 1.0, pan: float = 0.0) -> None:
        """Mix a sound in at ``at`` seconds. Parts outside the track are dropped."""
        source = stereo(sound, pan) if sound.ndim == 1 else sound
        start = round(at * SR)
        if start < 0:
            source, start = source[-start:], 0
        room = len(self.data) - start
        if room > 0:
            clipped = source[:room]
            self.data[start : start + len(clipped)] += clipped * gain


def reverb(x: Audio, rng: np.random.Generator, seconds: float = 2.0, damping: float = 5200) -> Audio:
    """Convolve with a synthetic stereo hall. Returns the wet signal only."""
    tail = filtered(noise(seconds, rng, 2), "lowpass", damping) * decay(seconds, seconds / 5, 0.006)[:, None]
    tail = filtered(tail, "highpass", 220)
    energy = np.sqrt(np.sum(tail**2, axis=0))
    if not energy.all():
        return np.zeros_like(x)
    tail /= energy
    wet = signal.oaconvolve(np.pad(x, ((int(0.018 * SR), 0), (0, 0))), tail, axes=0)
    result: Audio = wet[: len(x)]
    return result


def delay(x: Audio, seconds: float, feedback: float = 0.4, repeats: int = 5) -> Audio:
    """Ping-pong echo. Returns the wet signal only. The delay must be at least one sample long."""
    if not math.isfinite(seconds) or int(seconds * SR) < 1:
        raise ValueError(f"the delay must be at least one sample (1/{SR} s), not {seconds} s")
    out = np.zeros_like(x)
    for index in range(1, repeats + 1):
        shift = int(index * seconds * SR)
        if shift >= len(x):
            break
        tap = x[:-shift] if index % 2 else x[:-shift, ::-1]
        out[shift:] += tap * feedback**index
    return out


def sidechain(length: int, hits: list[float], depth: float = 0.8, release: float = 0.24) -> Audio:
    """Gain curve that ducks at every hit and recovers over ``release`` seconds.

    A hit before zero still lowers the start with the rest of its curve.
    """
    gain = np.ones(length)
    curve = 1 - depth * (1 - np.clip(timebase(release) / release, 0, 1) ** 1.5)
    for hit in hits:
        start = int(hit * SR)
        end = start + len(curve)
        if end <= 0:
            continue
        skipped = max(0, -start)
        window = gain[start + skipped : end]
        np.minimum(window, curve[skipped : skipped + len(window)], out=window)
    return gain[:, None]


def widen(x: Audio, amount: float) -> Audio:
    """Scale the side signal above 180 Hz, keeping the low end mono for phone and club playback."""
    side = filtered((x[:, 0] - x[:, 1]) / 2, "highpass", 180) * amount
    middle = x.mean(axis=1)
    return np.stack([middle + side, middle - side], axis=1)


def limit(x: Audio, ceiling_db: float = -1.8, lookahead: float = 0.004, release: float = 0.07) -> Audio:
    """Look-ahead peak limiter measured at four times oversampling."""
    ceiling = 10 ** (ceiling_db / 20)
    peaks = np.abs(signal.resample_poly(x, 4, 1, axis=0)).max(axis=1)
    peaks = peaks[: len(x) * 4].reshape(-1, 4).max(axis=1)
    target = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))
    width = int(lookahead * SR)
    held = ndimage.minimum_filter1d(target, 2 * width + 1)
    wide = ndimage.minimum_filter1d(target, int(release * SR))
    smooth = ndimage.uniform_filter1d(np.minimum(held, 0.5 * held + 0.5 * wide), width)
    result: Audio = x * smooth[:, None]
    return result


def as_stereo(x: Audio) -> Audio:
    """Return sound as samples by two channels. Mono, with one dimension or one column, goes to both channels."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, np.newaxis]
    if x.ndim != 2 or x.shape[1] not in (1, 2):
        shape = "(" + ", ".join(map(str, x.shape)) + ")"
        raise ValueError(f"sound must have the shape (samples,), (samples, 1) or (samples, 2), not {shape}")
    if not np.isfinite(x).all():
        raise ValueError("sound contains NaN or infinite values")
    result: Audio = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x
    return result


def loudness(x: Audio) -> float:
    """Integrated loudness in LUFS following ITU-R BS.1770 gating.

    Sound shorter than one 0.4 s block is measured as a single block. Silence and empty sound give minus infinity.
    """
    x = as_stereo(x)
    if not x.any():
        return -math.inf
    shelf = signal.lfilter(
        [1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585], x, axis=0
    )
    weighted = signal.lfilter([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621], shelf, axis=0)
    size, hop = min(int(0.4 * SR), len(x)), int(0.1 * SR)
    total = np.concatenate([[0.0], np.cumsum(np.sum(weighted**2, axis=1))])
    starts = np.arange(0, len(x) - size + 1, hop)
    power = (total[starts + size] - total[starts]) / size
    level = -0.691 + 10 * np.log10(np.maximum(power, 1e-12))
    gated = power[level > -70]
    if not gated.size:
        return -math.inf
    threshold = -0.691 + 10 * np.log10(gated.mean()) - 10
    return float(-0.691 + 10 * np.log10(power[(level > -70) & (level > threshold)].mean()))


def master(x: Audio, target_lufs: float = -14.0, drive: float = 1.15) -> Audio:
    """Glue, saturate and limit a mix until it reaches the target loudness. Silence stays silent."""
    x = filtered(as_stereo(x), "highpass", 32)
    x = x + 0.5 * filtered(x, "highpass", 3000, 1)
    peak = np.abs(x).max(initial=0)
    if peak == 0:
        return x
    x = np.tanh(x / peak * drive * 1.4) / np.tanh(drive * 1.4)
    out: Audio = x
    level = loudness(x)
    gain = 0.0 if level == -math.inf else target_lufs - level
    for _ in range(4):
        out = limit(x * 10 ** (gain / 20))
        gain += target_lufs - max(loudness(out), target_lufs - 60)
    return out


def write_wav(path: Path, x: Audio) -> Path:
    """Write sound as a 24-bit stereo WAV file. Mono is copied to both channels."""
    x = as_stereo(x)
    if not len(x):
        raise ValueError("sound is empty")
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = np.clip(x * 8_388_607, -8_388_608, 8_388_607).astype("<i4")
    packed = samples.reshape(-1, 1).view(np.uint8).reshape(-1, 4)[:, :3]
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(3)
        handle.setframerate(SR)
        handle.writeframes(packed.tobytes())
    return path
