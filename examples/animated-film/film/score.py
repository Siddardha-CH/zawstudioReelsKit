from pathlib import Path

import numpy as np

from reelskit.motion.timeline import load_sequence
from reelskit.sound import mix, synth

BEAT = 0.5
BARS = 6
TIMELINE = load_sequence(Path(__file__).parents[1] / "data" / "timeline.json")
LENGTH = TIMELINE.end
CHORDS = ((45, 57, 60, 64), (41, 53, 57, 60), (48, 55, 60, 64), (43, 55, 59, 62), (45, 57, 60, 64), (48, 55, 60, 67))


def _drums(rng: np.random.Generator) -> tuple[mix.Bus, list[float]]:
    drums = mix.Bus(LENGTH)
    kicks = [beat * BEAT for beat in range(BARS * 4 - 3)]
    for at in kicks:
        drums.add(synth.kick(), at, 0.9)
        drums.add(synth.hat(rng), at + BEAT / 2, 0.22, 0.3)
    for at in kicks[1::2]:
        drums.add(synth.clap(rng), at, 0.5)
    return drums, kicks


def _harmony(rng: np.random.Generator) -> mix.Bus:
    music = mix.Bus(LENGTH)
    for bar, (root, *chord) in enumerate(CHORDS):
        start = bar * 4 * BEAT
        music.add(synth.supersaw(chord, 4 * BEAT, rng) * synth.gate(4 * BEAT, 0.01, 0.2)[:, None], start, 0.16)
        for eighth in range(8):
            at = start + eighth * BEAT / 2
            music.add(synth.fm_bass(root - 12, 0.22), at, 0.34 if eighth % 2 else 0.2)
            music.add(synth.pluck(chord[eighth % 3] + 12), at, 0.3, -0.4 if eighth % 2 else 0.4)
    return music


def _effects(rng: np.random.Generator) -> mix.Bus:
    effects = mix.Bus(LENGTH)
    effects.add(synth.boom(), 0, 0.6)
    start = {name: part.start for name, part in TIMELINE.parts.items()}
    for scene in ("cut", "idea", "edges", "finish"):
        effects.add(synth.whoosh(rng, 0.5), start[scene] - 0.36, 0.35)
        effects.add(synth.crash(rng, 1.4), start[scene], 0.25)
    effects.add(synth.boom(1.2), start["idea"] + 1.2, 0.7)
    effects.add(synth.zap(), start["edges"] + 1.5, 0.25)
    for letter in range(18):
        effects.add(synth.click(2000 + 90 * (letter % 5)), start["finish"] + 0.81 + letter * 0.06, 0.3)
    effects.add(synth.bell(84), start["finish"] + 1.95, 0.5)
    return effects


def compose() -> synth.Audio:
    rng = np.random.default_rng(7)
    drums, kicks = _drums(rng)
    music, effects = _harmony(rng), _effects(rng)
    ducked = music.data * mix.sidechain(len(music.data), kicks, 0.6)
    room = mix.reverb(music.data * 0.12 + effects.data * 0.1, rng, 1.6)[: len(music.data)]
    return mix.master(drums.data + ducked + effects.data + room)
