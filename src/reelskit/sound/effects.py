"""Built-in effects by the names that ``cue()`` uses in a film page."""

from __future__ import annotations

import difflib
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from reelskit.sound import library, recipes, synth
from reelskit.sound.cues import Cue, moments, warn
from reelskit.sound.mix import Bus, as_stereo, loudness
from reelskit.standards import EFFECT_PEAK_OVER_VOICE_DB

EFFECT_LUFS = -20.0
MEASURED_S = 0.4
RISER_S = 1.5
WHOOSH_S, WHOOSH_PEAK = 0.7, 0.72
SEED = 1


@dataclass(frozen=True, slots=True)
class Effect:
    """A sound and its part before the cue, in seconds: a whoosh is loudest at its cue, and a riser ends there."""

    make: Callable[[np.random.Generator], synth.Audio]
    lead: float = 0


EFFECTS = {
    "bell": Effect(lambda _: synth.bell(84)),
    "boom": Effect(lambda _: synth.boom()),
    "clap": Effect(synth.clap),
    "click": Effect(lambda _: synth.click()),
    "crash": Effect(synth.crash),
    "hat": Effect(synth.hat),
    "kick": Effect(lambda _: synth.kick()),
    "pluck": Effect(lambda _: synth.pluck(72)),
    "riser": Effect(lambda random: synth.riser(random, RISER_S), RISER_S),
    "whoosh": Effect(lambda random: synth.whoosh(random, WHOOSH_S, WHOOSH_PEAK), WHOOSH_S * WHOOSH_PEAK),
    "zap": Effect(lambda _: synth.zap()),
}
NAMES = tuple(sorted(EFFECTS.keys() | library.EFFECTS.keys()))


def find_effect(name: str) -> Effect:
    """Return an effect of this module, or one of ``reels sfx``, which is loudest at its cue when it swells."""
    if name in EFFECTS:
        return EFFECTS[name]
    sound = recipes.effect(name)
    return Effect(lambda _: sound, recipes.loudest(sound) if name in library.SWELLING else 0)


def _levelled(effect: Effect) -> synth.Audio:
    """Make an effect as loud as the effects of a text film. A short one is limited by its peak."""
    sound = as_stereo(effect.make(np.random.default_rng(SEED)))
    silence = max(0, round(MEASURED_S * synth.SR) - len(sound))
    peak_db = 20 * math.log10(np.abs(sound).max())
    level = loudness(np.pad(sound, ((0, silence), (0, 0))))
    gain = min(EFFECT_LUFS - level, EFFECT_LUFS + EFFECT_PEAK_OVER_VOICE_DB - peak_db)
    result: synth.Audio = sound * 10 ** (gain / 20)
    return result


def _warn_about_unknown(name: str, cues: Sequence[Cue]) -> None:
    similar = " or ".join(f"'{match}'" for match in difflib.get_close_matches(name.lower(), NAMES))
    hint = f"did you mean {similar}?" if similar else f"the names are: {', '.join(NAMES)}"
    warn(f"no effect has the name '{name}', so its cue at {moments(cues)} is not heard, {hint}")


def play(bus: Bus, cues: Iterable[Cue], gain: float = 1) -> None:
    """Mix the cues in. An unknown name gives a warning, and the other cues are still heard."""
    by_name: dict[str, list[Cue]] = {}
    for cue in cues:
        by_name.setdefault(cue.sound, []).append(cue)
    for name, group in by_name.items():
        if name not in NAMES:
            _warn_about_unknown(name, group)
            continue
        effect = find_effect(name)
        sound = _levelled(effect)
        for cue in group:
            bus.add(sound, cue.at - effect.lead, gain * cue.strength)
