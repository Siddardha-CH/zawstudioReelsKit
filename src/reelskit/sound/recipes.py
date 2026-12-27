"""Makes the built-in sound effects with the synthesizer, without any recording. The seed varies each of them."""

from __future__ import annotations

import zlib
from collections.abc import Callable
from typing import Any

import numpy as np

from reelskit.delivery.profiles import pick
from reelskit.sound import synth
from reelskit.sound.mix import Bus, as_stereo, loudness, reverb
from reelskit.sound.synth import SR, Audio

type Recipe = Callable[[np.random.Generator], Audio]

EFFECT_LUFS = -16.0
HIGHEST_PEAK = 0.89
FADE_IN_S = 0.0003
FADE_OUT_S = 0.004


def _mixed(duration: float, *parts: tuple[Audio, float, float]) -> Audio:
    """Add sounds that are given as ``(sound, start in seconds, gain)``."""
    bus = Bus(duration)
    for sound, at, gain in parts:
        bus.add(sound, at, gain)
    return bus.data


def _in_a_room(x: Audio, rng: np.random.Generator, seconds: float, wet: float) -> Audio:
    dry = as_stereo(x)
    return dry + reverb(dry, rng, seconds) * wet


def _burst(rng: np.random.Generator, tau: float, band: tuple[float, float]) -> Audio:
    duration = tau * 6
    return synth.filtered(synth.noise(duration, rng), "bandpass", band) * synth.decay(duration, tau, 0.0005)


def _thump(frequency: float, tau: float) -> Audio:
    duration = tau * 6
    return np.sin(2 * np.pi * frequency * synth.timebase(duration)) * synth.decay(duration, tau, 0.001)


def _whoosh(rng: np.random.Generator) -> Audio:
    return synth.whoosh(rng, rng.uniform(0.62, 0.8), rng.uniform(0.62, 0.74), rng.uniform(4400, 6200))


def _swipe(rng: np.random.Generator) -> Audio:
    return synth.whoosh(rng, rng.uniform(0.24, 0.34), rng.uniform(0.36, 0.5), rng.uniform(6500, 9000))


def _rise(rng: np.random.Generator) -> Audio:
    return synth.riser(rng, rng.uniform(1.4, 1.7), rng.uniform(180, 260), rng.uniform(9500, 12500))


def _hit(rng: np.random.Generator) -> Audio:
    low = synth.boom(0.9, rng.uniform(110, 150), rng.uniform(40, 52))
    dry = _mixed(1.3, (low, 0, 0.9), (synth.kick(0.42, 1.4), 0, 0.7), (_burst(rng, 0.05, (300, 4200)), 0, 0.8))
    return _in_a_room(dry, rng, 1.1, 0.25)


def _boom(rng: np.random.Generator) -> Audio:
    low = synth.boom(rng.uniform(1.7, 2.1), rng.uniform(85, 110), rng.uniform(32, 40))
    return _in_a_room(_mixed(2.8, (low, 0, 1), (_burst(rng, 0.12, (120, 900)), 0, 0.5)), rng, 2.4, 0.4)


def _click(rng: np.random.Generator) -> Audio:
    pitch = rng.uniform(1900, 2900)
    return _mixed(0.09, (synth.click(pitch, rng.uniform(0.004, 0.007)), 0, 1), (synth.click(pitch * 0.7), 0.022, 0.35))


def _tick(rng: np.random.Generator) -> Audio:
    wood = _thump(rng.uniform(950, 1250), 0.012) + 0.5 * _thump(rng.uniform(1700, 2100), 0.012)
    return _mixed(0.12, (wood, 0, 1), (_burst(rng, 0.003, (2000, 7000)), 0, 0.4))


def _pop(rng: np.random.Generator) -> Audio:
    return synth.zap(rng.uniform(260, 360), rng.uniform(850, 1150), rng.uniform(0.09, 0.13))


def _key(rng: np.random.Generator) -> Audio:
    """One key goes down and comes up again, which is a second, quieter sound."""
    down = _burst(rng, rng.uniform(0.004, 0.007), (rng.uniform(900, 1500), 6500))
    up = _burst(rng, 0.003, (2200, 8000))
    thump = _thump(rng.uniform(150, 230), 0.012)
    return _mixed(0.16, (down, 0, 1), (thump, 0, 0.35), (up, rng.uniform(0.055, 0.085), 0.35))


def _typing(rng: np.random.Generator) -> Audio:
    times = 0.13 * np.arange(8) + rng.uniform(0, 0.055, 8)
    return _mixed(1.2, *((_key(rng), float(at), float(rng.uniform(0.6, 1))) for at in times))


def _camera(rng: np.random.Generator) -> Audio:
    """The mirror goes up, the shutter opens and closes."""
    closes = rng.uniform(0.075, 0.11)
    parts = [(_burst(rng, 0.009, (1100, 8000)), at, gain) for at, gain in ((0, 0.9), (0.018, 0.5), (closes, 1))]
    return _mixed(0.3, *parts, (_thump(rng.uniform(170, 240), 0.014), 0, 0.5), (_thump(320, 0.01), closes, 0.4))


def _paper(rng: np.random.Generator) -> Audio:
    """Many tiny cracks in a rustle that swells and fades."""
    duration = rng.uniform(0.5, 0.65)
    rustle = synth.filtered(synth.noise(duration, rng, 2), "bandpass", (1300, 9500))
    level = 0.12 * np.ones(len(rustle))
    for at in rng.uniform(0, duration * 0.9, 46):
        crack = synth.decay(0.03, rng.uniform(0.002, 0.007), 0.0008) * rng.uniform(0.3, 1)
        start = int(at * SR)
        level[start : start + len(crack)] += crack[: len(level) - start]
    return rustle * (level * np.sin(np.pi * np.linspace(0, 1, len(rustle)) ** 0.8))[:, None]


def _bells(notes: tuple[float, ...], gap: float, ring: float) -> Audio:
    parts = [(synth.bell(note, ring, ring * 0.28), index * gap, 0.8) for index, note in enumerate(notes)]
    return _mixed(ring + gap * len(notes), *parts)


def _notification(rng: np.random.Generator) -> Audio:
    note = rng.uniform(82, 86)
    return _in_a_room(_bells((note, note + 5), rng.uniform(0.11, 0.15), 0.7), rng, 0.8, 0.15)


def _success(rng: np.random.Generator) -> Audio:
    note = rng.uniform(74, 78)
    return _in_a_room(_bells((note, note + 4, note + 7, note + 12), rng.uniform(0.08, 0.1), 0.9), rng, 1.0, 0.18)


def _error(rng: np.random.Generator) -> Audio:
    note = rng.uniform(47, 51)
    low, lower = (
        synth.filtered(synth.saw(synth.midi(pitch), 0.15) * synth.gate(0.15, 0.004, 0.02), "lowpass", 2600)
        for pitch in (note, note - 5)
    )
    return _mixed(0.42, (low, 0, 0.8), (lower, rng.uniform(0.17, 0.2), 0.9))


def _bell(rng: np.random.Generator) -> Audio:
    return _in_a_room(_mixed(2.2, (synth.bell(rng.uniform(77, 81), 1.8, 0.45), 0, 1)), rng, 1.8, 0.3)


def _sparkle(rng: np.random.Generator) -> Audio:
    bus, times = Bus(1.5), rng.uniform(0, 0.7, 14)
    for at in times - times.min():
        note = 91 + int(rng.choice([0, 3, 5, 7, 10, 12, 15]))
        star = synth.bell(note, 0.6, rng.uniform(0.06, 0.14))
        bus.add(star, float(at), rng.uniform(0.3, 0.8), rng.uniform(-0.8, 0.8))
    return _in_a_room(bus.data, rng, 1.2, 0.35)


def _clap(rng: np.random.Generator) -> Audio:
    return _in_a_room(_mixed(0.6, (synth.clap(rng, rng.uniform(0.26, 0.34)), 0, 1)), rng, 0.5, 0.2)


def _crash(rng: np.random.Generator) -> Audio:
    return synth.crash(rng, rng.uniform(1.9, 2.5))


def _zap(rng: np.random.Generator) -> Audio:
    return synth.zap(rng.uniform(2400, 3300), rng.uniform(260, 380), rng.uniform(0.19, 0.26))


def _glitch(rng: np.random.Generator) -> Audio:
    """Short pieces of noise and buzz with few volume steps, thrown to the left and the right."""
    bus, at = Bus(0.5), 0.0
    while at < 0.4:
        length = rng.uniform(0.018, 0.06)
        buzz = synth.saw(rng.uniform(90, 1600), length) if rng.random() < 0.6 else synth.noise(length, rng) * 0.4
        steps = np.round(buzz * 5) / 5
        bus.add(steps * synth.gate(length, 0.001, 0.001), at, rng.uniform(0.5, 1), rng.uniform(-0.7, 0.7))
        at += length + rng.choice([0, 0, 0.02, 0.035])
    return bus.data


RECIPES: dict[str, Recipe] = {
    "whoosh": _whoosh,
    "swipe": _swipe,
    "rise": _rise,
    "hit": _hit,
    "boom": _boom,
    "click": _click,
    "tick": _tick,
    "pop": _pop,
    "typing": _typing,
    "camera": _camera,
    "paper": _paper,
    "notification": _notification,
    "success": _success,
    "error": _error,
    "bell": _bell,
    "sparkle": _sparkle,
    "clap": _clap,
    "crash": _crash,
    "zap": _zap,
    "glitch": _glitch,
}


def _finished(x: Audio) -> Audio:
    """Start and end in silence, so nothing clicks, and give every effect one loudness within the highest peak."""
    x = as_stereo(x).copy()
    start, end = int(FADE_IN_S * SR), int(FADE_OUT_S * SR)
    x[:start] *= np.linspace(0, 1, start)[:, None]
    x[-end:] *= np.linspace(1, 0, end)[:, None]
    peak = float(np.abs(x).max())
    gain = min(10 ** ((EFFECT_LUFS - loudness(x)) / 20), HIGHEST_PEAK / peak)
    result: Audio = x * gain
    return result


def effect(name: str, seed: int = 1) -> Audio:
    """Return the effect in stereo at 48 kHz. The same name and seed give the same sound, another seed a variant."""
    recipe = pick(RECIPES, name, "effect")
    return _finished(recipe(np.random.default_rng([zlib.crc32(name.encode()), seed])))


def loudest(x: Audio, window: float = 0.02) -> float:
    """Return the second at which the sound is strongest. It is the moment that belongs on the cut."""
    size = min(int(window * SR), len(x))
    power: Any = np.convolve(np.sum(x**2, axis=1), np.ones(size), "same")
    return float(np.argmax(power) / SR)
