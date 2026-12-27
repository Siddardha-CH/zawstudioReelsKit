"""Sound of an animated film that has no ``score.py``: the cues of its page, played with the built-in effects."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from reelskit.film.soundtrack import Track, save_sound
from reelskit.film.spec import EFFECT
from reelskit.film.tracks import level_effects
from reelskit.motion.spec import MotionSpec
from reelskit.sound.cues import Cue


def save_cue_sound(cues: Sequence[Cue], spec: MotionSpec, target: Path) -> Track | None:
    """Save the cues at the loudness of the film, or return None when none of them can be heard."""
    if not cues:
        return None
    from reelskit.sound.effects import play
    from reelskit.sound.mix import Bus, write_wav

    bus = Bus(spec.duration)
    play(bus, cues)
    peak = abs(bus.data).max(initial=0)
    if not peak:
        return None
    mixed = write_wav(target.with_stem(f"{target.stem}-cues"), bus.data / max(peak, 1))
    track = level_effects(mixed, spec.lufs)
    save_sound(["-i", str(track.file), "-af", track.filters], target)
    return Track(target, "anull", gain=track.gain).made_of([Track(mixed, "anull", EFFECT)])
